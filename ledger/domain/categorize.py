"""Guess an expense's category from its description.

Two sources, in this order:
  1. What this user chose before for the same description ("chai" → whatever they
     picked last time). Their own habits beat any rule.
  2. Keyword rules for common Indian merchants and everyday words.
  3. What this user chose before for a description sharing a distinctive word.

Nothing leaves the server, and the guess is only ever a suggestion: the person
adding the expense sees it and can change it.
"""

from __future__ import annotations

import re
from collections import Counter

RULES: dict[str, list[str]] = {
    "Transport": [                  # getting around town; trips away are Travel
        "uber", "ola", "rapido", "auto", "rickshaw", "cab", "taxi", "metro", "bus", "train", "local train",
        "railway", "airport", "petrol", "diesel", "fuel", "cng", "parking", "toll", "fastag", "bike service",
        "car service", "car wash", "car maintenance", "bike maintenance", "blablacar",
        "metro card", "metro recharge", "metro card recharge", "fastag recharge",   # beat Bills' "recharge"
    ],
    "Food & Drinks": [              # eating out and ordering in; food for home is Groceries
        "swiggy", "zomato", "chai", "tea", "coffee", "starbucks", "ccd", "cafe", "café", "lunch", "dinner",
        "breakfast", "brunch", "snack", "snacks", "samosa", "pizza", "burger", "biryani", "dosa", "thali",
        "restaurant", "dhaba", "food", "dominos", "domino's", "kfc", "mcdonald", "mcdonalds", "subway",
        "bakery", "cake", "juice", "drinks", "beer", "wine", "bar", "ice cream", "sweets",
    ],
    "Groceries": [
        "groceries", "grocery", "kirana", "blinkit", "zepto", "bigbasket", "big basket", "instamart",
        "swiggy instamart", "jiomart", "dmart", "d-mart", "big bazaar", "supermarket", "nature's basket",
        "ration", "milk", "curd", "eggs", "vegetables", "veggies", "sabzi", "fruits", "atta",
    ],
    "Rent & Housing": [
        "rent", "house rent", "flat rent", "pg", "maintenance", "society", "society maintenance",
        "brokerage", "security deposit", "property tax",
    ],
    "Bills & Utilities": [
        "bill", "electricity", "electricity bill", "power bill", "water bill", "phone bill", "mobile bill",
        "wifi", "wi-fi", "internet", "broadband", "fibernet", "recharge", "mobile plan", "airtel", "jio",
        "bsnl", "postpaid", "prepaid", "dth", "tata play", "tata sky", "gas", "gas bill", "cylinder",
        "gas cylinder", "lpg", "indane", "bharat gas", "hp gas", "piped gas", "insurance", "claude",
        "chatgpt", "icloud", "google one",
    ],
    "EMIs & Loans": [
        "emi", "emis", "loan", "home loan", "car loan", "bike loan", "personal loan", "education loan",
        "loan repayment", "instalment", "installment",
    ],
    "Health": [
        "doctor", "hospital", "clinic", "medicine", "medicines", "pharmacy", "chemist", "apollo",
        "apollo pharmacy", "1mg", "tata 1mg", "pharmeasy", "netmeds", "practo", "dentist", "physio",
        "blood test", "lab test", "diagnostics", "checkup", "check-up", "health insurance", "gym", "gym fees",
        "gym membership", "cult", "cult.fit", "cultfit", "yoga",
    ],
    "Education": [
        "school", "school fees", "college", "college fees", "fees", "tuition", "coaching", "course",
        "courses", "udemy", "coursera", "unacademy", "byju's", "byjus", "exam", "exam fees", "textbook",
        "textbooks",
    ],
    "Travel": [                     # trips away from home ("hotel" alone often means a restaurant)
        "flight", "flights", "indigo", "air india", "vistara", "akasa", "spicejet", "irctc", "train ticket",
        "redbus", "hotel booking", "hotel stay", "oyo", "airbnb", "makemytrip", "goibibo", "cleartrip",
        "trip", "holiday", "vacation", "resort", "visa",
    ],
    "Entertainment": [
        "netflix", "prime video", "hotstar", "jiohotstar", "spotify", "youtube premium", "apple music",
        "movie", "movies", "cinema", "pvr", "inox", "bookmyshow", "concert", "gig", "game", "games", "steam",
        "playstation", "xbox", "bowling", "party", "club", "theatre", "theater", "museum", "amusement",
    ],
    "Shopping": [
        "amazon", "flipkart", "myntra", "ajio", "nykaa", "meesho", "tata cliq", "croma", "reliance digital",
        "clothes", "shirt", "tshirt", "t-shirt", "jeans", "trousers", "shoes", "sneakers", "dress", "kurta",
        "saree", "jacket", "watch", "electronics", "phone", "iphone", "laptop", "headphones", "earphones",
        "charger", "gift", "decathlon", "ikea", "mall", "furniture", "books", "book", "stationery",
    ],
    "Services": [                   # people you pay to do something for you
        "salon", "haircut", "barber", "parlour", "parlor", "laundry", "dry clean", "ironing", "tailor",
        "repair", "plumber", "electrician", "carpenter", "pest control", "maid", "cook", "driver",
        "urban company", "courier",
    ],
}

# The seven categories added to the original six, and where their expenses went before they
# existed. Old expenses are never moved without asking (see db.recategorize_candidates), and a
# client that only knows the original six gets the old home instead (see fit).
FOLDS_INTO: dict[str, str] = {
    "Groceries": "Food & Drinks",
    "Rent & Housing": "Services",
    "Bills & Utilities": "Services",
    "EMIs & Loans": "Services",
    "Health": "Services",
    "Education": "Services",
    "Travel": "Transport",
}


def fit(name: str | None, available) -> str | None:
    """`name` if `available` has it, otherwise the category it used to be part of, if that's there."""
    if name is None or name in available:
        return name
    old = FOLDS_INTO.get(name)
    return old if old in available else None


# Words too common to say anything about a category.
STOPWORDS = {
    "the", "and", "for", "with", "from", "to", "at", "in", "on", "of", "a", "an", "my", "our", "some",
    "paid", "pay", "payment", "bought", "buy", "order", "new", "extra", "misc", "other", "stuff", "things",
}

_PATTERNS = sorted(
    ((category, kw, re.compile(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])")) for category, kws in RULES.items() for kw in kws),
    key=lambda item: -len(item[1]),   # longest keyword wins ("air india" before "india")
)


def normalise(description: str) -> str:
    return " ".join(str(description or "").lower().split())


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z']{2,}", text) if w not in STOPWORDS}


def from_rules(description: str) -> str | None:
    text = normalise(description)
    if not text:
        return None
    for category, _kw, pattern in _PATTERNS:
        if pattern.search(text):
            return category
    return None


def guess(description: str, history: list[tuple[str, str]] | None = None) -> str | None:
    """Best guess for this description, or None when there's nothing to go on.

    `history` is this user's past (description, category) pairs, most recent first.
    """
    text = normalise(description)
    if not text:
        return None
    history = history or []

    for past, category in history:                  # 1. the same description as before
        if normalise(past) == text:
            return category

    if rule := from_rules(text):                    # 2. keyword rules
        return rule

    words = _words(text)                            # 3. shares a distinctive word with a past expense
    if words:
        votes = Counter(category for past, category in history if words & _words(normalise(past)))
        if votes:
            return votes.most_common(1)[0][0]
    return None
