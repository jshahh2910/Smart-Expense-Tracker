"""Spending forecasts.

Two numbers, both built to resist one-off spikes (a pair of shoes, a trip):

* **Month-end projection** – what you've already spent this month, plus your
  usual pace for the days that are left. "Usual" is your *typical month*: the
  median of your recent complete months, so one unusually big month can't
  drag it around.
* **Next month** – the median of your last six months, where the current month
  counts as its projection rather than its partial total.

Months with nothing logged are skipped (they're gaps in logging, not months
of zero spending). Both functions read expenses.csv by default; pass `df` and
`today` to forecast from other data.
"""

from __future__ import annotations

import calendar

import pandas as pd

HISTORY_MONTHS = 6


def _load(df: pd.DataFrame | None = None) -> pd.DataFrame:
    if df is None:
        try:
            df = pd.read_csv("expenses.csv")
        except FileNotFoundError:
            return pd.DataFrame({"amount": pd.Series(dtype=float), "date": pd.Series(dtype="datetime64[ns]")})
    out = pd.DataFrame({
        "amount": pd.to_numeric(df["amount"], errors="coerce").fillna(0.0),
        "date": pd.to_datetime(df["date"], format="mixed", dayfirst=True, errors="coerce"),
    })
    return out.dropna(subset=["date"])


def _today(today=None) -> pd.Timestamp:
    return pd.Timestamp(today).normalize() if today is not None else pd.Timestamp.today().normalize()


def _logged_months(df: pd.DataFrame) -> pd.Series:
    """Total per calendar month, only for months that have at least one expense."""
    return df.groupby(df["date"].dt.to_period("M"))["amount"].sum().sort_index()


def typical_month(df: pd.DataFrame | None = None, today=None, n: int = HISTORY_MONTHS) -> float | None:
    """Median of the last `n` complete months you logged (the current month is excluded)."""
    df, today = _load(df), _today(today)
    months = _logged_months(df)
    complete = months[months.index < today.to_period("M")].tail(n)
    return float(complete.median()) if len(complete) else None


def predict_monthly_expense(df: pd.DataFrame | None = None, today=None) -> dict | None:
    """Projected total for the current calendar month."""
    df, today = _load(df), _today(today)
    month = today.to_period("M")
    this_month = df[(df["date"].dt.to_period("M") == month) & (df["date"] <= today + pd.Timedelta(days=1))]
    spent = float(this_month["amount"].sum())
    days_in_month = calendar.monthrange(today.year, today.month)[1]
    days_elapsed = today.day
    days_left = days_in_month - days_elapsed
    base = typical_month(df, today)

    if base is not None:
        remaining = base * days_left / days_in_month   # your usual pace for the rest of the month
        method = "typical"
    elif spent > 0:
        remaining = spent / days_elapsed * days_left    # no history yet: extend this month's own pace
        method = "pace"
    else:
        return None

    return {
        "month": month,
        "total_spent": spent,
        "daily_average": spent / days_elapsed,
        "days_elapsed": days_elapsed,
        "days_left": days_left,
        "days_in_month": days_in_month,
        "typical_month": base,
        "remaining": remaining,
        "predicted_total": spent + remaining,
        "method": method,
    }


def predict_next_month(df: pd.DataFrame | None = None, today=None, n: int = HISTORY_MONTHS) -> dict | None:
    """Forecast for next calendar month: median of the last `n` months (current month as projected)."""
    df, today = _load(df), _today(today)
    month = today.to_period("M")
    months = _logged_months(df)
    history = months[months.index < month]
    current = predict_monthly_expense(df, today)
    if current is not None:
        history = pd.concat([history, pd.Series({month: current["predicted_total"]})])
    recent = history.tail(n)
    if recent.empty:
        return None
    return {
        "month": month + 1,
        "recent_months": recent.to_dict(),
        "prediction": float(recent.median()),
        "projected_current": current["predicted_total"] if current else None,
    }
