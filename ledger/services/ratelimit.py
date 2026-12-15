"""Counting attempts for rate limits and lockouts, in the database (so it works across server processes).

Keys say what is limited: "signin:<email>:<ip>", "signup-ip:<ip>", "mail:<email>", and so on.
"""

from __future__ import annotations

import time

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ledger.store.models import RateEvent


def record(db: Session, *keys: str) -> None:
    now = time.time()
    db.add_all([RateEvent(key=k, at=now) for k in keys])
    db.flush()


def count(db: Session, key: str, window: float) -> tuple[int, float | None]:
    """How many attempts in the window, and when the oldest of them happened."""
    row = db.execute(select(func.count(), func.min(RateEvent.at)).where(
        RateEvent.key == key, RateEvent.at > time.time() - window)).one()
    return int(row[0]), row[1]


def retry_after(db: Session, key: str, window: float, limit: int) -> int:
    """Seconds until another attempt is allowed (0: allowed now)."""
    n, oldest = count(db, key, window)
    if n < limit or oldest is None:
        return 0
    return max(1, int(oldest + window - time.time()))


def clear(db: Session, key: str) -> None:
    db.execute(delete(RateEvent).where(RateEvent.key == key))


def purge(db: Session, older_than: float = 86400) -> int:
    """Forget attempts older than a day (6.9: run daily by the jobs, not only when a new one comes in)."""
    res = db.execute(delete(RateEvent).where(RateEvent.at < time.time() - older_than))
    return res.rowcount or 0
