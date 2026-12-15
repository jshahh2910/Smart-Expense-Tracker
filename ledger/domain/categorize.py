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
    "Transport": [
        "uber", "ola", "rapido", "auto", "rickshaw", "cab", "taxi", "metro", "bus", "train", "irctc", "railway",
        "flight", "airport", "indigo", "air india", "vistara", "akasa", "spicejet", "petrol", "diesel", "fuel",
        "cng", "parking", "toll", "fastag", "bike service", "car service", "redbus", "blablacar",
    ],
    "Food & Drinks": [
        "swiggy", "zomato", "chai", "tea", "coffee", "starbucks", "ccd", "cafe", "café", "lunch", "dinner",
        "breakfast", "brunch", "snack", "snacks", "samosa", "pizza", "burger", "biryani", "dosa", "thali",
        "restaurant", "dhaba", "food", "dominos", "domino's", "kfc", "mcdonald", "mcdonalds", "subway",
        "groceries", "grocery", "blinkit", "zepto", "bigbasket", "instamart", "dmart", "milk", "vegetables",
        "fruits", "bakery", "cake", "juice", "drinks", "beer", "wine", "bar", "ice cream", "sweets",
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
    "Services": [
        "rent", "electricity", "bill", "wifi", "wi-fi", "internet", "broadband", "recharge", "mobile plan",
        "airtel", "jio", "bsnl", "postpaid", "prepaid", "gas", "cylinder", "water bill", "maintenance",
        "insurance", "emi", "loan", "subscription", "gym", "salon", "haircut", "barber", "laundry",
        "dry clean", "doctor", "hospital", "clinic", "medicine", "medicines", "pharmacy", "apollo",
        "chemist", "dentist", "claude", "chatgpt", "icloud", "google one", "course", "fees", "tuition",
        "repair", "plumber", "electrician", "maid", "cook", "society",
    ],
}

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
