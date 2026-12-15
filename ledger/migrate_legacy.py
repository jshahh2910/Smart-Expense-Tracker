"""Move accounts and expenses from the old Streamlit database into the new server's database.

    python -m ledger.migrate_legacy [--source data/ledger.db] [--include-demo] [--dry-run]

* The old file is opened read-only and never changed.
* Passwords keep working: the old and new servers store them the same way (scrypt).
* Existing accounts count as verified: their owners have been signing in already.
* Demo expenses (import_key "demo:...") are left behind unless --include-demo is given.
* Safe to run again: each old expense becomes one new expense with the key "legacy:<old id>",
  so a second run adds nothing.
"""

from __future__ import annotations

import argparse
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy import select

from ledger.config import ROOT
from ledger.store import database
from ledger.store.models import Account, Category, Expense, User
from ledger.store.seed import seed_user


def _when(text: str | None) -> datetime | None:
    if not text:
        return None
    d = datetime.fromisoformat(text)
    return d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo else d


def run(source: Path, include_demo: bool = False, dry_run: bool = False) -> dict:
    old = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    old.row_factory = sqlite3.Row
    database.migrate()
    report = {"users": 0, "users_existing": 0, "expenses": 0, "already_moved": 0, "demo_left": 0, "deleted_kept": 0}
    db = database.new_session()
    try:
        for u in old.execute("SELECT * FROM users ORDER BY id"):
            email = u["email"].strip().lower()
            user = db.scalar(select(User).where(User.email == email))
            if user is None:
                user = User(email=email, name=u["name"], password_hash=u["password_hash"], google_sub=u["google_sub"],
                            email_verified_at=_when(u["created_at"]), created_at=_when(u["created_at"]),
                            onboarded_at=_when(u["created_at"]))
                db.add(user)
                db.flush()
                seed_user(db, user)
                report["users"] += 1
            else:
                report["users_existing"] += 1
            cats = {c.name: c.id for c in db.scalars(select(Category).where(Category.user_id == user.id))}
            accts = {a.name: a.id for a in db.scalars(select(Account).where(Account.user_id == user.id))}
            moved = set(db.scalars(select(Expense.import_key).where(Expense.user_id == user.id,
                                                                    Expense.import_key.like("legacy:%"))))
            for e in old.execute("SELECT * FROM expenses WHERE user_id = ? ORDER BY id", (u["id"],)):
                if (e["import_key"] or "").startswith("demo:") and not include_demo:
                    report["demo_left"] += 1
                    continue
                key = f"legacy:{e['id']}"
                if key in moved:
                    report["already_moved"] += 1
                    continue
                if e["category"] not in cats:          # a name the defaults don't have: keep it as a category
                    c = Category(user_id=user.id, name=e["category"][:40], color="#868E96", icon="dots",
                                 position=len(cats))
                    db.add(c)
                    db.flush()
                    cats[c.name] = c.id
                if e["payment_method"] not in accts:
                    a = Account(user_id=user.id, name=e["payment_method"][:40], kind="wallet", position=len(accts))
                    db.add(a)
                    db.flush()
                    accts[a.name] = a.id
                created = _when(e["created_at"]) or datetime.now(timezone.utc).replace(tzinfo=None)
                db.add(Expense(
                    user_id=user.id, amount_minor=int(e["amount_paise"]), original_minor=int(e["amount_paise"]),
                    currency="INR", category_id=cats[e["category"]], account_id=accts[e["payment_method"]],
                    description=e["description"] or "", date=date.fromisoformat(e["date"]), import_key=key,
                    created_at=created, updated_at=_when(e["updated_at"]) or created,
                    deleted_at=_when(e["deleted_at"])))
                report["expenses"] += 1
                report["deleted_kept"] += e["deleted_at"] is not None
        if dry_run:
            db.rollback()
        else:
            db.commit()
    finally:
        db.close()
        old.close()
    return report


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--source", type=Path, default=ROOT / "data" / "ledger.db")
    p.add_argument("--include-demo", action="store_true")
    p.add_argument("--dry-run", action="store_true", help="show what would move, change nothing")
    a = p.parse_args()
    print(run(a.source, a.include_demo, a.dry_run))


if __name__ == "__main__":
    main()
