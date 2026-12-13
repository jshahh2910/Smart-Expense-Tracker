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
