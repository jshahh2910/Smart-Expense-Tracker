"""Recurring dates (9.3) and budget status (9.1), as pure functions."""

from __future__ import annotations

import calendar
from datetime import date, timedelta


def add_period(d: date, frequency: str, interval: int = 1, anchor_day: int | None = None) -> date:
    """The next date after `d`. Monthly and yearly keep the original day where the month has it
    (31 Jan -> 28 Feb -> 31 Mar), using `anchor_day` as the day to return to."""
    interval = max(1, int(interval))
    if frequency == "weekly":
        return d + timedelta(weeks=interval)
    months = interval * (12 if frequency == "yearly" else 1)
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    day = min(anchor_day or d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def due_dates(start: date, next_date: date, frequency: str, interval: int, upto: date,
              end: date | None = None, limit: int = 400) -> list[date]:
    """Every due date from `next_date` up to and including `upto` (and `end`, if set)."""
    out, d = [], next_date
    while d <= upto and (end is None or d <= end) and len(out) < limit:
        out.append(d)
        d = add_period(d, frequency, interval, start.day)
    return out


def budget_status(limit_minor: int, spent_minor: int, today: date) -> dict:
    """How a monthly budget is going: share used, what's left per day, and a level for colour.
    "over" past the limit; "warn" from 80% used, or when spending is ahead of the month's pace."""
    dim = calendar.monthrange(today.year, today.month)[1]
    days_left = dim - today.day + 1
    used = spent_minor / limit_minor if limit_minor else 0.0
    pace = today.day / dim
    level = "over" if spent_minor > limit_minor else "warn" if used >= 0.8 or used > pace + 0.15 else "ok"
    left = max(0, limit_minor - spent_minor)
    return {"limit": limit_minor, "spent": spent_minor, "left": left, "used": used,
            "days_left": days_left, "per_day_left": left // days_left if days_left else 0, "level": level}
