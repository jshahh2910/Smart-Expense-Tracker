"""Money and text helpers shared by the API and the jobs. Amounts are whole minor units (paise)."""

from __future__ import annotations

import unicodedata
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

MAX_AMOUNT = 10_000_000            # 1 crore in major units: anything above is almost certainly a typo
MAX_DESCRIPTION = 120

# Currencies whose minor unit isn't a hundredth (ISO 4217). Everything else has two decimals.
MINOR_DIGITS = {"JPY": 0, "KRW": 0, "VND": 0, "CLP": 0, "ISK": 0, "HUF": 2, "BHD": 3, "KWD": 3, "OMR": 3,
                "JOD": 3, "TND": 3}
SYMBOLS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "AED": "AED ", "SGD": "S$",
           "AUD": "A$", "CAD": "C$", "CHF": "CHF ", "THB": "฿"}


def digits(currency: str) -> int:
    return MINOR_DIGITS.get((currency or "INR").upper(), 2)


def to_minor(amount, currency: str = "INR") -> int:
    """A typed amount (number or text like "1,250.50") to whole minor units, rounding half up."""
    try:
        d = Decimal(str(amount).strip().replace(",", "").replace("₹", ""))
    except (InvalidOperation, ValueError):
        raise ValueError("Enter an amount greater than zero.") from None
    if not d.is_finite():
        raise ValueError("Enter an amount greater than zero.")
    return int((d * (10 ** digits(currency))).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def to_major(minor: int, currency: str = "INR") -> float:
    return minor / (10 ** digits(currency))


def convert(minor: int, from_currency: str, rate: str, to_currency: str) -> int:
    """Minor units in one currency to minor units in another, at `rate` (to-units per 1 from-unit)."""
    major = Decimal(minor) / (10 ** digits(from_currency))
    out = major * Decimal(rate) * (10 ** digits(to_currency))
    return int(out.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def clean_text(value, limit: int) -> str:
    """Normalise, turn control characters into spaces, collapse whitespace and trim to `limit`."""
    value = unicodedata.normalize("NFC", str(value or ""))
    value = "".join(" " if unicodedata.category(ch)[0] == "C" else ch for ch in value)
    return " ".join(value.split())[:limit]


def _indian_group(n: int) -> str:
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts) + "," + tail


def fmt(minor: int, currency: str = "INR", decimals: bool = False) -> str:
    """₹1,25,000 for rupees (lakh grouping), $1,250 for others. Used in emails and exports."""
    d = digits(currency)
    sign = "-" if minor < 0 else ""
    minor = abs(minor)
    whole, frac = divmod(minor, 10 ** d) if d else (minor, 0)
    if not decimals and d:
        whole = int((Decimal(minor) / (10 ** d)).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    grouped = _indian_group(whole) if currency == "INR" else f"{whole:,}"
    out = f"{sign}{SYMBOLS.get(currency, currency + ' ')}{grouped}"
    if decimals and d:
        out += f".{frac:0{d}d}"
    return out
