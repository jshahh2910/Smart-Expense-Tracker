"""SQLite storage for Ledger: users, their expenses, sign-in sessions.

Every expense belongs to one user, and every query that reads or changes
expenses takes the user's id, so one account can never see or delete
another account's data.

The database lives at data/ledger.db (override with the LEDGER_DB
environment variable). Tables are created on first use.
"""

from __future__ import annotations

import csv
import math
import os
import sqlite3
import time
import unicodedata
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

CATEGORIES = ["Food & Drinks", "Shopping", "Entertainment", "Transport", "Services", "Other"]
PAYMENT_METHODS = ["UPI", "Card", "Cash", "Net Banking"]
MAX_AMOUNT = 10_000_000          # ₹1 crore: anything above is almost certainly a typo
MAX_DESCRIPTION = 120
EARLIEST_DATE = date(2000, 1, 1)

ROOT = Path(__file__).resolve().parent
COLUMNS = ["id", "amount", "category", "description", "date", "payment_method"]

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
            con.executescript(SCHEMA)
            _ready.add(str(path))
            try:
                os.chmod(path, 0o600)   # readable by the owner of this machine account only
            except OSError:
                pass
        with con:
            yield con
    finally:
        con.close()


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


def validate_expense(amount, category, description, when, payment_method) -> tuple:
    """Return the cleaned values, or raise ValueError with a message for the user."""
    try:
        amount = round(float(amount), 2)
    except (TypeError, ValueError):
        raise ValueError("Enter an amount greater than zero.") from None
    if not math.isfinite(amount) or amount <= 0:
        raise ValueError("Enter an amount greater than zero.")
    if amount > MAX_AMOUNT:
        raise ValueError(f"Amounts above ₹{MAX_AMOUNT:,} aren't accepted. Check for an extra zero.")
    if category not in CATEGORIES:
        raise ValueError("Pick a category from the list.")
    if payment_method not in PAYMENT_METHODS:
        raise ValueError("Pick a payment method from the list.")
    when = pd.Timestamp(when).date()
    if when > date.today():
        raise ValueError("The date can't be in the future.")
    if when < EARLIEST_DATE:
        raise ValueError("The date is too far in the past.")
    return amount, category, clean_text(description, MAX_DESCRIPTION), when.isoformat(), payment_method


def add_expense(user_id: int, amount, category, description, when, payment_method) -> int:
    values = validate_expense(amount, category, description, when, payment_method)
    with connect() as con:
        cur = con.execute(
            "INSERT INTO expenses (user_id, amount, category, description, date, payment_method, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, *values, _now()),
        )
        return int(cur.lastrowid)


def update_expense(user_id: int, expense_id: int, amount, category, description, when, payment_method) -> bool:
    """Change one expense if, and only if, it belongs to this user. Same checks as adding."""
    values = validate_expense(amount, category, description, when, payment_method)
    with connect() as con:
        cur = con.execute(
            "UPDATE expenses SET amount = ?, category = ?, description = ?, date = ?, payment_method = ?"
            " WHERE id = ? AND user_id = ?",
            (*values, int(expense_id), user_id),
        )
        return cur.rowcount == 1


def get_expense(user_id: int, expense_id: int) -> dict | None:
    with connect() as con:
        row = con.execute(f"SELECT {', '.join(COLUMNS)} FROM expenses WHERE id = ? AND user_id = ?",
                          (int(expense_id), user_id)).fetchone()
    return dict(row) if row else None


def delete_expense(user_id: int, expense_id: int) -> bool:
    """Delete one expense if, and only if, it belongs to this user."""
    with connect() as con:
        cur = con.execute("DELETE FROM expenses WHERE id = ? AND user_id = ?", (int(expense_id), user_id))
        return cur.rowcount == 1


def list_expenses(user_id: int) -> pd.DataFrame:
    with connect() as con:
        rows = con.execute(
            f"SELECT {', '.join(COLUMNS)} FROM expenses WHERE user_id = ? ORDER BY date, id", (user_id,)
        ).fetchall()
    df = pd.DataFrame([tuple(r) for r in rows], columns=COLUMNS)
    df["id"] = df["id"].astype(int)
    df["amount"] = df["amount"].astype(float)
    df["description"] = df["description"].astype(str)
    df["date"] = pd.to_datetime(df["date"], format="%Y-%m-%d", errors="coerce")
    return df


def count_csv_rows(path: str | Path) -> int:
    try:
        with open(path, newline="") as f:
            return max(sum(1 for _ in csv.reader(f)) - 1, 0)
    except OSError:
        return 0


def import_csv(user_id: int, path: str | Path) -> int:
    """Copy expenses from the old expenses.csv into this account. Returns how many were imported.

    Rows that don't pass validation are skipped; unknown categories become Other.
    """
    imported = 0
    with open(path, newline="") as f:
        reader = csv.reader(f)
        next(reader, None)
        for row in reader:
            if len(row) < 5:
                continue
            amount, category, description, raw_date, payment = row[:5]
            category = {"Food": "Food & Drinks"}.get(category.strip(), category.strip())
            if category not in CATEGORIES:
                category = "Other"
            when = pd.to_datetime(raw_date, dayfirst=True, errors="coerce")
            if pd.isna(when):
                continue
            try:
                add_expense(user_id, amount, category, description, when, payment.strip())
                imported += 1
            except ValueError:
                continue
    return imported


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
