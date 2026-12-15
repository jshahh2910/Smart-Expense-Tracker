"""What every new account starts with: the six categories and four ways to pay."""

from __future__ import annotations

from sqlalchemy.orm import Session

from ledger.store.models import Account, Category, User

# Colours checked for deuteranopia and protanopia contrast against each other (8.12).
CATEGORIES = [
    ("Food & Drinks", "#E8590C", "restaurant"),
    ("Shopping", "#7048E8", "bag"),
    ("Entertainment", "#D6336C", "film"),
    ("Transport", "#1C7ED6", "car"),
    ("Services", "#0CA678", "tool"),
    ("Other", "#868E96", "dots"),
]
ACCOUNTS = [("UPI", "upi"), ("Card", "card"), ("Cash", "cash"), ("Net Banking", "bank")]


def seed_user(db: Session, user: User) -> None:
    db.add_all([Category(user_id=user.id, name=n, color=c, icon=i, position=k)
                for k, (n, c, i) in enumerate(CATEGORIES)])
    db.add_all([Account(user_id=user.id, name=n, kind=kind, position=k) for k, (n, kind) in enumerate(ACCOUNTS)])
    db.flush()
