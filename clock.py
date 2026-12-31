"""The user's own clock.

"Today", "this week" and "this month" must follow the person using the app, not
the server: a server in Frankfurt would otherwise start an Indian user's new
month five and a half hours late. The browser reports its timezone to Streamlit
(st.context.timezone); everything date-related asks this module.
"""

from __future__ import annotations

import os
from datetime import date
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd
import streamlit as st

# Used when the browser hasn't said (tests, scripts). Overridable for deployments elsewhere.
DEFAULT_TZ = os.environ.get("LEDGER_DEFAULT_TZ", "Asia/Kolkata")


def tz_name() -> str:
    try:
        name = st.context.timezone
    except Exception:
        name = None
    if isinstance(name, str) and name:
        try:
            ZoneInfo(name)
            return name
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return DEFAULT_TZ


def now() -> pd.Timestamp:
    """The user's local date and time, as a naive timestamp (like the dates stored for expenses)."""
    return pd.Timestamp.now(tz=tz_name()).tz_localize(None)


def today() -> pd.Timestamp:
    """Midnight at the start of the user's today."""
    return now().normalize()


def today_date() -> date:
    return today().date()


def days_counted(month: pd.Period, started: pd.Timestamp, as_of: pd.Timestamp | None = None) -> tuple[int, pd.Timestamp]:
    """The days a month's daily average is spread over, and the first of them.

    Every calendar day counts, spent on or not (₹30,000 over a month with 10 spending days is
    ₹1,000 a day, not ₹3,000). The days run from the 1st, or from the day you started logging
    if that was later, to today in the current month or the last day of a past one. Overview
    and Analytics both use this, so the two pages never show different daily averages."""
    as_of = (today() if as_of is None else as_of).normalize()
    first = max(month.start_time, pd.Timestamp(started).normalize())
    last = min(month.end_time.normalize(), as_of)
    return max((last - first).days + 1, 0), first


QUIET_DAYS = 14


def quiet_since(last: pd.Timestamp | None, as_of: pd.Timestamp | None = None) -> pd.Timestamp | None:
    """The day of your last expense, when nothing has been logged for QUIET_DAYS or more since.

    After two weeks with nothing at all, it's far likelier you stopped logging than stopped spending.
    Forecast and Insights then say so instead of comparing an empty month with your usual one, which
    read as "₹14,982 under a usual December" and every category "down"."""
    if last is None or pd.isna(last):
        return None
    as_of = (today() if as_of is None else as_of).normalize()
    last = pd.Timestamp(last).normalize()
    return last if (as_of - last).days >= QUIET_DAYS else None


def short_date(when: pd.Timestamp, as_of: pd.Timestamp | None = None) -> str:
    """31 May, or 31 May 2025 when it isn't this year."""
    as_of = today() if as_of is None else as_of
    return f"{when.day} {when:%b}" + ("" if when.year == as_of.year else f" {when.year}")
