"""SQLite storage for Ledger: users, their expenses, sign-in sessions.

Every expense belongs to one user, and every query that reads or changes
expenses takes the user's id, so one account can never see or delete
another account's data.

The database lives at data/ledger.db (override with the LEDGER_DB
environment variable). It is created on first use and upgraded in place:
each change to its structure is a numbered migration (see MIGRATIONS), and
the database remembers which ones it has had in PRAGMA user_version.

Money is stored as whole paise (integers), never as floating point, so totals
are exact. Code outside this module works in rupees.
"""

from __future__ import annotations

import csv
import hashlib
import os
import re
import sqlite3
import time
import unicodedata
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

import pandas as pd

import categorize

# Everyday spending first, the rarer kinds after, Other last. The first six were all there was until
# the seven newer ones were added (categorize.FOLDS_INTO): their names never change, so no expense
# is ever re-filed without the person saying so (recategorize_candidates, move_to_category).
CATEGORIES = [
    "Food & Drinks", "Groceries", "Transport", "Shopping", "Bills & Utilities", "Rent & Housing", "EMIs & Loans",
    "Health", "Entertainment", "Travel", "Education", "Services", "Other",
]
PAYMENT_METHODS = ["UPI", "Card", "Cash", "Net Banking"]
MAX_AMOUNT = 10_000_000          # ₹1 crore: anything above is almost certainly a typo
MAX_DESCRIPTION = 120
EARLIEST_DATE = date(2000, 1, 1)
UNDO_DAYS = 30                   # deleted expenses can be restored for this long, then they're purged

ROOT = Path(__file__).resolve().parent
COLUMNS = ["id", "amount_paise", "category", "description", "date", "payment_method"]

# Version 1: the first schema. Fresh databases are created at version 1, then migrated.
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name          TEXT NOT NULL,
    password_hash TEXT,                 -- NULL for Google-only accounts
    google_sub    TEXT UNIQUE,          -- Google's stable account id
    csv_offer_done INTEGER NOT NULL DEFAULT 0,  -- answered the offer to bring in expenses.csv
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS expenses (
    id             INTEGER PRIMARY KEY,
    user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    amount         REAL NOT NULL CHECK (amount > 0),
    category       TEXT NOT NULL,
    description    TEXT NOT NULL DEFAULT '',
    date           TEXT NOT NULL,       -- ISO yyyy-mm-dd
    payment_method TEXT NOT NULL,
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS expenses_by_user ON expenses(user_id, date);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,        -- sha256 of the cookie value; the raw token is never stored
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS login_failures (
    key TEXT NOT NULL,                  -- "email:<address>" or "ip:<address>"
    at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS login_failures_by_key ON login_failures(key, at);
"""

# MIGRATIONS[i] takes the database from version i + 1 to version i + 2. Append only; never edit one
# that has shipped. Each runs in a single transaction together with its version bump.
MIGRATIONS = [
    # 1 → 2: money in whole paise; deleted expenses kept for Undo; import keys stop duplicate imports.
    """
    CREATE TABLE expenses_v2 (
        id             INTEGER PRIMARY KEY,
        user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        amount_paise   INTEGER NOT NULL CHECK (amount_paise > 0),
        category       TEXT NOT NULL,
        description    TEXT NOT NULL DEFAULT '',
        date           TEXT NOT NULL,              -- ISO yyyy-mm-dd, the user's local date
        payment_method TEXT NOT NULL,
        created_at     TEXT NOT NULL,
        updated_at     TEXT,
        deleted_at     TEXT,                       -- set by delete; cleared by Undo; purged after UNDO_DAYS
        import_key     TEXT                        -- fingerprint of the CSV row it came from, if imported
    );
    INSERT INTO expenses_v2 (id, user_id, amount_paise, category, description, date, payment_method, created_at)
        SELECT id, user_id, CAST(ROUND(amount * 100) AS INTEGER), category, description, date, payment_method, created_at
        FROM expenses;
    DROP TABLE expenses;
    ALTER TABLE expenses_v2 RENAME TO expenses;
    CREATE INDEX expenses_by_user ON expenses(user_id, date);
    CREATE UNIQUE INDEX expenses_import_key ON expenses(user_id, import_key) WHERE import_key IS NOT NULL;
    """,
    # 2 → 3: one-time links for resetting a forgotten password. Only a SHA-256 of each link's token is kept.
    """
    CREATE TABLE password_resets (
        token_hash TEXT PRIMARY KEY,
        user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        created_at REAL NOT NULL,
        expires_at REAL NOT NULL,
        used_at    REAL
    );
    CREATE INDEX password_resets_by_user ON password_resets(user_id);
    """,
    # 3 → 4: the one-time offer to move older expenses into the newer categories. Accounts made from
    # now on have always had them, so only the ones already here are offered it.
    """
    ALTER TABLE users ADD COLUMN categories_review_done INTEGER NOT NULL DEFAULT 1;
    UPDATE users SET categories_review_done = 0;
    """,
    # 4 → 5: sign-ups waiting for their email to be confirmed. The account is only made when the
    # emailed link is opened, so the sign-up form never has to say whether an email already has one.
    # Accounts that exist are untouched. Only a SHA-256 of each link's token is kept.
    """
    CREATE TABLE pending_signups (
        token_hash    TEXT PRIMARY KEY,
        email         TEXT NOT NULL COLLATE NOCASE,
        name          TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        created_at    REAL NOT NULL,
        expires_at    REAL NOT NULL
    );
    CREATE INDEX pending_signups_by_email ON pending_signups(email);
    """,
]
SCHEMA_VERSION = len(MIGRATIONS) + 1


def db_path() -> Path:
    return Path(os.environ.get("LEDGER_DB", ROOT / "data" / "ledger.db"))


_ready: set[str] = set()


@contextmanager
def connect():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        if str(path) not in _ready:
            con.execute("PRAGMA journal_mode = WAL")
            migrate(con)
            con.execute("DELETE FROM expenses WHERE deleted_at < ?",
                        ((datetime.now(timezone.utc) - timedelta(days=UNDO_DAYS)).isoformat(timespec="seconds"),))
            con.commit()
            _ready.add(str(path))
            try:
                os.chmod(path, 0o600)   # readable by the owner of this machine account only
            except OSError:
                pass
        with con:
            yield con
    finally:
        con.close()


def migrate(con: sqlite3.Connection) -> int:
    """Bring the database up to SCHEMA_VERSION. Returns the version it started at."""
    start = version = con.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:                         # brand new, or created before versioning existed (= version 1)
        con.executescript(SCHEMA)
        con.execute("PRAGMA user_version = 1")
        version = 1
    while version < SCHEMA_VERSION:
        con.executescript(f"BEGIN; {MIGRATIONS[version - 1]} PRAGMA user_version = {version + 1}; COMMIT;")
        version += 1
    return start


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------- users

def create_user(email: str, name: str, password_hash: str | None = None, google_sub: str | None = None) -> int:
    with connect() as con:
        cur = con.execute(
            "INSERT INTO users (email, name, password_hash, google_sub, created_at) VALUES (?, ?, ?, ?, ?)",
            (email, name, password_hash, google_sub, _now()),
        )
        return int(cur.lastrowid)


def _user(where: str, value) -> dict | None:
    with connect() as con:
        row = con.execute(f"SELECT * FROM users WHERE {where} = ?", (value,)).fetchone()
    return dict(row) if row else None


def get_user(user_id: int) -> dict | None:
    return _user("id", user_id)


def get_user_by_email(email: str) -> dict | None:
    return _user("email", email)


def get_user_by_google(sub: str) -> dict | None:
    return _user("google_sub", sub)


def count_users() -> int:
    with connect() as con:
        return con.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def link_google(user_id: int, sub: str) -> None:
    with connect() as con:
        con.execute("UPDATE users SET google_sub = ? WHERE id = ?", (sub, user_id))


def set_password_hash(user_id: int, password_hash: str) -> None:
    with connect() as con:
        con.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id))


def mark_csv_offer_done(user_id: int) -> None:
    with connect() as con:
        con.execute("UPDATE users SET csv_offer_done = 1 WHERE id = ?", (user_id,))


def set_categories_review_done(user_id: int, done: bool = True) -> None:
    with connect() as con:
        con.execute("UPDATE users SET categories_review_done = ? WHERE id = ?", (int(done), user_id))


def first_user_id() -> int | None:
    with connect() as con:
        row = con.execute("SELECT MIN(id) FROM users").fetchone()
    return row[0]


def delete_user(user_id: int) -> None:
    """Remove the account, all its expenses and all its sessions."""
    with connect() as con:
        con.execute("DELETE FROM users WHERE id = ?", (user_id,))


# ---------------------------------------------------------------- expenses

def clean_text(value: str, limit: int) -> str:
    """Normalise, strip control characters and trim to a length limit."""
    value = unicodedata.normalize("NFC", str(value or ""))
    value = "".join(" " if unicodedata.category(ch)[0] == "C" else ch for ch in value)
    return " ".join(value.split())[:limit]


class FieldError(ValueError):
    """A ValueError for the person, naming the field it's about, so a form can show it under that field."""

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


AMOUNT_TEXT = re.compile(r"-?(\d+(\.\d*)?|\.\d+)")      # typed amounts: digits and one point, nothing else


def to_paise(amount) -> int:
    """Rupees (number or text, such as "1,850" or "₹ 2,300.50") to whole paise, rounding half up.
    Raises ValueError if it isn't a number."""
    text = "".join(str(amount).replace(",", "").replace("₹", "").split())
    if isinstance(amount, str) and text and not AMOUNT_TEXT.fullmatch(text):
        raise FieldError("amount", "Enter the amount as a number, like 250 or 1,850.")
    try:
        d = Decimal(text)
    except (InvalidOperation, ValueError):
        raise FieldError("amount", "Enter an amount greater than zero.") from None
    if not d.is_finite():
        raise FieldError("amount", "Enter an amount greater than zero.")
    return int((d * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def latest_date_anywhere() -> date:
    """Today's date somewhere on Earth that's furthest ahead (UTC+14).

    Used when the caller doesn't say what "today" is for the user: it never rejects a
    date that is today for someone, wherever they are.
    """
    return datetime.now(timezone(timedelta(hours=14))).date()


def validate_expense(amount, category, description, when, payment_method, today: date | None = None) -> tuple:
    """Return (paise, category, description, iso_date, payment_method), or raise ValueError for the user.

    `today` is the user's own date (from their timezone); dates after it are refused.
    """
    paise = to_paise(amount)
    if paise <= 0:
        raise FieldError("amount", "Enter an amount greater than zero.")
    if paise > MAX_AMOUNT * 100:
        # In words: "₹10,000,000" reads as ten million, not the crore it is to the people using Ledger.
        raise FieldError("amount", "Amounts above ₹1 crore aren't accepted. Check for an extra zero.")
    if category not in CATEGORIES:
        raise FieldError("category", "Pick a category from the list.")
    if payment_method not in PAYMENT_METHODS:
        raise FieldError("payment", "Pick a payment method from the list.")
    when = pd.Timestamp(when).date()
    if when > (today or latest_date_anywhere()):
        raise FieldError("date", "The date can't be in the future.")
    if when < EARLIEST_DATE:
        raise FieldError("date", "The date is too far in the past.")
    return paise, category, clean_text(description, MAX_DESCRIPTION), when.isoformat(), payment_method


def add_expense(user_id: int, amount, category, description, when, payment_method, today: date | None = None) -> int:
    values = validate_expense(amount, category, description, when, payment_method, today)
    with connect() as con:
        cur = con.execute(
            "INSERT INTO expenses (user_id, amount_paise, category, description, date, payment_method, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, *values, _now()),
        )
        return int(cur.lastrowid)


def update_expense(user_id: int, expense_id: int, amount, category, description, when, payment_method,
                   today: date | None = None) -> bool:
    """Change one expense if, and only if, it belongs to this user. Same checks as adding."""
    values = validate_expense(amount, category, description, when, payment_method, today)
    with connect() as con:
        cur = con.execute(
            "UPDATE expenses SET amount_paise = ?, category = ?, description = ?, date = ?, payment_method = ?,"
            " updated_at = ? WHERE id = ? AND user_id = ? AND deleted_at IS NULL",
            (*values, _now(), int(expense_id), user_id),
        )
        return cur.rowcount == 1


def _row(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["amount"] = d.pop("amount_paise") / 100
    return d


def get_expense(user_id: int, expense_id: int) -> dict | None:
    with connect() as con:
        row = con.execute(f"SELECT {', '.join(COLUMNS)} FROM expenses WHERE id = ? AND user_id = ? AND deleted_at IS NULL",
                          (int(expense_id), user_id)).fetchone()
    return _row(row) if row else None


def delete_expense(user_id: int, expense_id: int) -> bool:
    """Delete one expense if, and only if, it belongs to this user.

    It's kept, hidden, for UNDO_DAYS so Undo can bring back exactly the same expense.
    """
    with connect() as con:
        cur = con.execute("UPDATE expenses SET deleted_at = ? WHERE id = ? AND user_id = ? AND deleted_at IS NULL",
                          (_now(), int(expense_id), user_id))
        return cur.rowcount == 1


def restore_expense(user_id: int, expense_id: int) -> bool:
    """Undo a delete: the same expense, same id and history, back in the list."""
    with connect() as con:
        cur = con.execute("UPDATE expenses SET deleted_at = NULL WHERE id = ? AND user_id = ? AND deleted_at IS NOT NULL",
                          (int(expense_id), user_id))
        return cur.rowcount == 1


def list_expenses(user_id: int) -> pd.DataFrame:
    """This user's expenses. `amount` is in rupees (exact: paise / 100); `paise` is the stored integer."""
    with connect() as con:
        rows = con.execute(
            f"SELECT {', '.join(COLUMNS)} FROM expenses WHERE user_id = ? AND deleted_at IS NULL ORDER BY date, id",
            (user_id,),
        ).fetchall()
    df = pd.DataFrame([tuple(r) for r in rows], columns=COLUMNS)
    df["id"] = df["id"].astype(int)
    df["paise"] = df.pop("amount_paise").astype("int64")
    df["amount"] = df["paise"] / 100
    df["description"] = df["description"].astype(str)
    df["date"] = pd.to_datetime(df["date"], format="%Y-%m-%d", errors="coerce")
    return df[["id", "amount", "category", "description", "date", "payment_method", "paise"]]


def category_history(user_id: int, limit: int = 500) -> list[tuple[str, str]]:
    """This user's recent (description, category) pairs, newest first, for guessing categories."""
    with connect() as con:
        rows = con.execute(
            "SELECT description, category FROM expenses WHERE user_id = ? AND deleted_at IS NULL AND description != ''"
            " ORDER BY COALESCE(updated_at, created_at) DESC, id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
    return [(r[0], r[1]) for r in rows]


def guess_category(user_id: int, description: str) -> str | None:
    return categorize.guess(description, category_history(user_id))


def recategorize_candidates(user_id: int) -> list[dict]:
    """Expenses that look like they belong in one of the newer categories: the keyword rules say so,
    and they sit where such an expense had to go before it existed (categorize.FOLDS_INTO), or in
    Other. Newest first, each with "to", the category suggested. Only ever offered: see move_to_category."""
    homes = sorted({*categorize.FOLDS_INTO.values(), "Other"})
    with connect() as con:
        rows = con.execute(
            f"SELECT {', '.join(COLUMNS)} FROM expenses WHERE user_id = ? AND deleted_at IS NULL AND description != ''"
            f" AND category IN ({', '.join('?' * len(homes))}) ORDER BY date DESC, id DESC", (user_id, *homes)).fetchall()
    out, rule = [], {}
    for r in rows:
        key = categorize.normalise(r["description"])
        new = rule[key] if key in rule else rule.setdefault(key, categorize.from_rules(key))
        if new in categorize.FOLDS_INTO and r["category"] in (categorize.FOLDS_INTO[new], "Other"):
            out.append({**_row(r), "to": new})
    return out


def move_to_category(user_id: int, moves: dict[int, str]) -> int:
    """File each of these expenses ({id: category}) under its category, only this user's.
    Returns how many changed."""
    if any(c not in CATEGORIES for c in moves.values()):
        raise ValueError("Pick a category from the list.")
    now = _now()
    with connect() as con:
        return sum(con.execute(
            "UPDATE expenses SET category = ?, updated_at = ? WHERE id = ? AND user_id = ? AND deleted_at IS NULL"
            " AND category != ?", (category, now, int(expense_id), user_id, category)).rowcount
            for expense_id, category in moves.items())


def last_payment_method(user_id: int) -> str | None:
    """How this user paid for the expense they added most recently, or None before their first."""
    with connect() as con:
        row = con.execute(
            "SELECT payment_method FROM expenses WHERE user_id = ? AND deleted_at IS NULL"
            " ORDER BY created_at DESC, id DESC LIMIT 1",
            (user_id,),
        ).fetchone()
    return row[0] if row and row[0] in PAYMENT_METHODS else None


def recent_categories(user_id: int, limit: int = 4) -> list[str]:
    """The categories this user filed their latest expenses under, most recent first, at most `limit`."""
    with connect() as con:
        rows = con.execute(
            "SELECT category FROM expenses WHERE user_id = ? AND deleted_at IS NULL"
            " GROUP BY category ORDER BY MAX(created_at) DESC, MAX(id) DESC",
            (user_id,),
        ).fetchall()
    return [r[0] for r in rows if r[0] in CATEGORIES][:limit]


# ------------------------------------------------------------------ import

PAYMENT_ALIASES = {
    "upi": "UPI", "gpay": "UPI", "google pay": "UPI", "phonepe": "UPI", "paytm": "UPI", "bhim": "UPI",
    "card": "Card", "credit card": "Card", "debit card": "Card", "credit": "Card", "debit": "Card",
    "cash": "Cash",
    "net banking": "Net Banking", "netbanking": "Net Banking", "neft": "Net Banking", "imps": "Net Banking",
    "bank transfer": "Net Banking",
}
CATEGORY_ALIASES = {
    "food": "Food & Drinks", "food and drinks": "Food & Drinks", "food & drink": "Food & Drinks",
    "eating out": "Food & Drinks", "dining": "Food & Drinks", "grocery": "Groceries",
    "travel & transport": "Transport", "commute": "Transport", "fuel": "Transport",
    "bills": "Bills & Utilities", "utilities": "Bills & Utilities", "bills and utilities": "Bills & Utilities",
    "rent": "Rent & Housing", "housing": "Rent & Housing", "rent and housing": "Rent & Housing",
    "emi": "EMIs & Loans", "emis": "EMIs & Loans", "loan": "EMIs & Loans", "loans": "EMIs & Loans",
    "emis and loans": "EMIs & Loans", "medical": "Health", "healthcare": "Health", "health & fitness": "Health",
    "fitness": "Health", "education & learning": "Education", "trips": "Travel", "misc": "Other",
    "miscellaneous": "Other",
}
_DATE_PARTS = re.compile(r"^\s*(\d{1,4})[/\-.](\d{1,2})[/\-.](\d{1,4})\s*$")


@dataclass
class ImportReport:
    """What an import will do (preview) or did. Rows are numbered as in the file (header = row 1)."""
    ready: list[dict] = field(default_factory=list)                 # rows that will be added
    skipped: list[tuple[int, str]] = field(default_factory=list)    # (row number, reason)
    duplicates: int = 0                                             # rows already imported before
    guessed: int = 0                                                # rows whose category was guessed
    date_order: str = "day/month/year"
    date_order_assumed: bool = False                                # every date was ambiguous (like 05/06/2024)
    added: int = 0                                                  # set after importing

    @property
    def total(self) -> int:
        return len(self.ready) + len(self.skipped) + self.duplicates


def _detect_date_order(raw_dates: list[str]) -> tuple[str, bool]:
    """Day/month or month/day, decided from the whole file. Returns (order, assumed)."""
    first_big = second_big = False
    for raw in raw_dates:
        m = _DATE_PARTS.match(raw)
        if not m or len(m.group(1)) == 4:          # ISO dates are unambiguous
            continue
        a, b = int(m.group(1)), int(m.group(2))
        first_big |= a > 12
        second_big |= b > 12
    if second_big and not first_big:
        return "month/day/year", False
    return "day/month/year", not first_big         # Indian convention when nothing proves otherwise


def _parse_date(raw: str, order: str) -> date:
    m = _DATE_PARTS.match(raw)
    if not m:
        raise ValueError(f"\"{raw.strip()}\" isn't a date")
    a, b, c = m.groups()
    if len(a) == 4:
        y, mo, d = int(a), int(b), int(c)
    elif order == "month/day/year":
        mo, d, y = int(a), int(b), int(c)
    else:
        d, mo, y = int(a), int(b), int(c)
    if y < 100:
        y += 2000
    try:
        return date(y, mo, d)
    except ValueError:
        raise ValueError(f"\"{raw.strip()}\" isn't a real date") from None


def _import_key(fields: list[str], occurrence: int) -> str:
    """Fingerprint of the raw CSV row (plus which copy it is, so genuine repeats in one file both count)."""
    raw = "|".join(" ".join(f.split()).lower() for f in fields) + f"|{occurrence}"
    return hashlib.sha256(raw.encode()).hexdigest()


def read_csv_import(user_id: int, path: str | Path) -> ImportReport:
    """Preview an import: read and check every row, without writing anything."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    body = [(i, r) for i, r in enumerate(rows[1:], start=2) if any(c.strip() for c in r)]
    report = ImportReport()
    report.date_order, report.date_order_assumed = _detect_date_order([r[3] for _, r in body if len(r) >= 4])
    history = category_history(user_id)
    seen: Counter = Counter()
    candidates = []
    for n, r in body:
        if len(r) < 5:
            report.skipped.append((n, "has fewer than 5 columns"))
            continue
        amount, category, description, raw_date, payment = (c.strip() for c in r[:5])
        if description[:1] == "'" and description[1:2] in ("=", "+", "-", "@"):
            description = description[1:]        # written by export_csv to keep spreadsheets from running it
        try:
            when = _parse_date(raw_date, report.date_order)
        except ValueError as e:
            report.skipped.append((n, str(e)))
            continue
        named = {c.lower(): c for c in CATEGORIES}          # "groceries" is Groceries
        category = CATEGORY_ALIASES.get(category.lower()) or named.get(category.lower(), category)
        guessed = False
        if category not in CATEGORIES:
            category = categorize.guess(description, history) or "Other"
            guessed = True
        method = PAYMENT_ALIASES.get(payment.lower(), payment)
        if method not in PAYMENT_METHODS:
            report.skipped.append((n, f"\"{payment}\" isn't a payment method Ledger knows (UPI, Card, Cash, Net Banking)"))
            continue
        try:
            values = validate_expense(amount, category, description, when, method)
        except ValueError as e:
            report.skipped.append((n, f"{str(e).rstrip('.')} (amount \"{amount}\")"))
            continue
        key_fields = [amount, r[1], description, raw_date, payment]
        seen[tuple(key_fields)] += 1
        key = _import_key(key_fields, seen[tuple(key_fields)])
        candidates.append({"row": n, "values": values, "key": key, "guessed": guessed})

    with connect() as con:
        existing = {k for (k,) in con.execute(
            "SELECT import_key FROM expenses WHERE user_id = ? AND import_key IS NOT NULL", (user_id,))}
    for c in candidates:
        if c["key"] in existing:
            report.duplicates += 1
        else:
            report.ready.append(c)
            report.guessed += c["guessed"]
    return report


def import_csv(user_id: int, path: str | Path) -> ImportReport:
    """Import every valid row in one transaction: all of it lands, or none of it does.

    Rows imported before (same content, same position among identical rows) are skipped,
    so importing the same file twice never creates duplicates.
    """
    report = read_csv_import(user_id, path)
    now = _now()
    with connect() as con:
        before = con.total_changes
        con.executemany(
            # Only a repeat import is skipped; any other constraint failure aborts the whole import.
            "INSERT INTO expenses (user_id, amount_paise, category, description, date, payment_method,"
            " created_at, import_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
            [(user_id, *c["values"], now, c["key"]) for c in report.ready],
        )
        report.added = con.total_changes - before
    report.duplicates += len(report.ready) - report.added
    return report


def count_csv_rows(path: str | Path) -> int:
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            return sum(1 for r in list(csv.reader(f))[1:] if any(c.strip() for c in r))
    except OSError:
        return 0


# ---------------------------------------------------------------- sessions

def create_session(token_hash: str, user_id: int, ttl_seconds: float) -> None:
    now = time.time()
    with connect() as con:
        con.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
        con.execute("INSERT INTO sessions VALUES (?, ?, ?, ?)", (token_hash, user_id, now, now + ttl_seconds))


def session_user(token_hash: str) -> int | None:
    with connect() as con:
        row = con.execute(
            "SELECT user_id FROM sessions WHERE token_hash = ? AND expires_at > ?", (token_hash, time.time())
        ).fetchone()
    return int(row[0]) if row else None


def delete_session(token_hash: str) -> None:
    with connect() as con:
        con.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))


def delete_sessions(user_id: int, keep: str | None = None) -> None:
    """Sign a user out everywhere, optionally keeping one session (the current one)."""
    with connect() as con:
        con.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash IS NOT ?", (user_id, keep))


# ------------------------------------------------------------ rate limiting

def record_failure(*keys: str) -> None:
    now = time.time()
    with connect() as con:
        con.execute("DELETE FROM login_failures WHERE at < ?", (now - 86400,))
        con.executemany("INSERT INTO login_failures VALUES (?, ?)", [(k, now) for k in keys])


def recent_failures(key: str, window_seconds: float) -> tuple[int, float | None]:
    """How many failures for this key in the window, and when the oldest of them happened."""
    with connect() as con:
        row = con.execute(
            "SELECT COUNT(*), MIN(at) FROM login_failures WHERE key = ? AND at > ?", (key, time.time() - window_seconds)
        ).fetchone()
    return int(row[0]), row[1]


def clear_failures(key: str) -> None:
    with connect() as con:
        con.execute("DELETE FROM login_failures WHERE key = ?", (key,))


# ---------------------------------------------------------- password resets

def create_password_reset(user_id: int, token_hash: str, expires_at: float) -> None:
    """Store a new reset link for this user. Any older unused link of theirs stops working."""
    now = time.time()
    with connect() as con:
        con.execute("DELETE FROM password_resets WHERE expires_at < ?", (now - 86400,))
        con.execute("DELETE FROM password_resets WHERE user_id = ? AND used_at IS NULL", (user_id,))
        con.execute("INSERT INTO password_resets VALUES (?, ?, ?, ?, NULL)", (token_hash, user_id, now, expires_at))


def password_reset_user(token_hash: str) -> int | None:
    """The user a reset link belongs to, while it is unused and unexpired."""
    with connect() as con:
        row = con.execute(
            "SELECT user_id FROM password_resets WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?",
            (token_hash, time.time()),
        ).fetchone()
    return int(row[0]) if row else None


def use_password_reset(token_hash: str) -> int | None:
    """Spend a reset link: returns its user once, and None every time after (or if it has expired)."""
    now = time.time()
    with connect() as con:
        cur = con.execute(
            "UPDATE password_resets SET used_at = ? WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?",
            (now, token_hash, now),
        )
        if cur.rowcount != 1:
            return None
        return int(con.execute("SELECT user_id FROM password_resets WHERE token_hash = ?", (token_hash,)).fetchone()[0])


# ------------------------------------------------------------ sign-ups waiting for their email

def create_pending_signup(token_hash: str, email: str, name: str, password_hash: str, expires_at: float) -> None:
    """Keep a sign-up until its emailed link is opened. An older waiting sign-up for the same email
    stops working: only the newest link does, as with password resets."""
    now = time.time()
    with connect() as con:
        con.execute("DELETE FROM pending_signups WHERE expires_at < ?", (now,))
        con.execute("DELETE FROM pending_signups WHERE email = ?", (email,))
        con.execute("INSERT INTO pending_signups VALUES (?, ?, ?, ?, ?, ?)",
                    (token_hash, email, name, password_hash, now, expires_at))


def renew_pending_signup(email: str, token_hash: str, expires_at: float) -> dict | None:
    """Give a waiting sign-up a new link (for "Send it again"). None if there is none, or it ran out."""
    with connect() as con:
        cur = con.execute("UPDATE pending_signups SET token_hash = ?, expires_at = ? WHERE email = ? AND expires_at > ?",
                          (token_hash, expires_at, email, time.time()))
        if cur.rowcount != 1:
            return None
        row = con.execute("SELECT * FROM pending_signups WHERE token_hash = ?", (token_hash,)).fetchone()
    return dict(row)


def take_pending_signup(token_hash: str) -> dict | None:
    """Spend a sign-up link: returns the sign-up once, and None every time after (or if it has expired)."""
    with connect() as con:
        row = con.execute("SELECT * FROM pending_signups WHERE token_hash = ? AND expires_at > ?",
                          (token_hash, time.time())).fetchone()
        if not row or con.execute("DELETE FROM pending_signups WHERE token_hash = ?", (token_hash,)).rowcount != 1:
            return None
    return dict(row)


# ------------------------------------------------------------------ export

CSV_HEADER = ["Amount", "Category", "Description", "Date", "Paid with"]   # the columns import_csv reads
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value: str) -> str:
    """A cell no spreadsheet will run as a formula: text that starts with = + - @ (or a tab or a
    return) gets a leading apostrophe, which spreadsheets show as plain text (OWASP's advice on CSV
    injection). A description like "=HYPERLINK(...)" then opens as words, not a link."""
    return "'" + value if value.startswith(_FORMULA_START) else value


def export_csv(user_id: int) -> str:
    """All of this user's expenses as CSV text, oldest first, in the columns Ledger imports. Amounts
    come straight from the stored paise, so they're exact."""
    import io

    with connect() as con:
        rows = con.execute(
            "SELECT amount_paise, category, description, date, payment_method FROM expenses"
            " WHERE user_id = ? AND deleted_at IS NULL ORDER BY date, id", (user_id,)).fetchall()
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(CSV_HEADER)
    for paise, category, description, day, method in rows:
        w.writerow([f"{paise // 100}.{paise % 100:02d}", csv_safe(category), csv_safe(description or ""), day,
                    csv_safe(method)])
    return out.getvalue()
