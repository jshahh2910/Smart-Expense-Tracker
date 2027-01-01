"""Spending forecasts.

Two numbers, both built to resist one-off spikes (a pair of shoes, a trip):

* **Month-end projection** – what you've already spent this month, plus your
  usual pace for the days that are left. "Usual" is your *typical month*: the
  median of your recent complete months, so one unusually big month can't
  drag it around.
* **Next month** – the median of your last six months, where the current month
  counts as its projection rather than its partial total.

Months with nothing logged are skipped (they're gaps in logging, not months
of zero spending). Every function takes the expenses as a table (date, amount,
and category for the outlook) and `today`, so results never depend on files
or the clock.
"""

from __future__ import annotations

import calendar
import re

import pandas as pd

from ledger.domain import categorize

HISTORY_MONTHS = 6


def _load(df: pd.DataFrame) -> pd.DataFrame:
    """Just the amount and date of each expense, cleaned (10.7: the caller always passes the table)."""
    if df is None:
        raise TypeError("Pass the expenses as a table; forecasts no longer read expenses.csv.")
    out = pd.DataFrame({
        "amount": pd.to_numeric(df["amount"], errors="coerce").fillna(0.0),
        "date": pd.to_datetime(df["date"], format="mixed", dayfirst=True, errors="coerce"),
    })
    return out.dropna(subset=["date"])


ONE_OFF_FACTOR = 10      # this many times your typical expense...
ONE_OFF_MIN = 5000.0     # ...and at least this much, to count as a one-off

# Paid every month by nature. In your first month there's no earlier rent to match, so without this
# the first rent and EMI were "one-offs" (Insights: "Rent for January … was a one-off").
RECURRING_CATEGORIES = frozenset({"Rent & Housing", "EMIs & Loans"})
_ONE_TIME_HOUSING = re.compile(r"(?<![a-z])(deposit|brokerage|property tax)(?![a-z])")   # housing, paid once


def _recurring_by_nature(category, description) -> bool:
    """Rent or an EMI, by its category or, for older expenses filed under Services, by its description."""
    text = categorize.normalise(description)
    if _ONE_TIME_HOUSING.search(text):
        return False
    return category in RECURRING_CATEGORIES or categorize.from_rules(text) in RECURRING_CATEGORIES


def one_off_mask(df: pd.DataFrame) -> pd.Series:
    """True for expenses that are one-off big purchases (a laptop, a flight), not regular spending.

    Big means at least ONE_OFF_FACTOR times your median expense and at least ₹ONE_OFF_MIN.
    Something similar in the same category in another month (fees) is recurring, not a one-off,
    and rent and EMIs are never one-offs, even in your first month (a deposit still can be).
    Needs a handful of expenses to know what "typical" is.
    """
    mask = pd.Series(False, index=df.index)
    if len(df) < 5:
        return mask
    amounts = df["amount"].astype(float)
    big = amounts >= max(ONE_OFF_FACTOR * float(amounts.median()), ONE_OFF_MIN)
    months = df["date"].dt.to_period("M")
    has_description = "description" in df
    for i in df.index[big]:
        amt, cat, month = amounts[i], df.at[i, "category"], months[i]
        if _recurring_by_nature(cat, df.at[i, "description"] if has_description else ""):
            continue
        similar = (df["category"] == cat) & amounts.between(0.8 * amt, 1.25 * amt) & (months != month)
        mask[i] = not similar.any()
    return mask


def _today(today=None) -> pd.Timestamp:
    return pd.Timestamp(today).normalize() if today is not None else pd.Timestamp.today().normalize()


def _logged_months(df: pd.DataFrame) -> pd.Series:
    """Total per calendar month, only for months that have at least one expense."""
    return df.groupby(df["date"].dt.to_period("M"))["amount"].sum().sort_index()


def typical_month(df: pd.DataFrame, today=None, n: int = HISTORY_MONTHS) -> float | None:
    """Median of the last `n` complete months you logged (the current month is excluded)."""
    df, today = _load(df), _today(today)
    months = _logged_months(df)
    complete = months[months.index < today.to_period("M")].tail(n)
    return float(complete.median()) if len(complete) else None


def predict_monthly_expense(df: pd.DataFrame, today=None) -> dict | None:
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


def predict_next_month(df: pd.DataFrame, today=None, n: int = HISTORY_MONTHS) -> dict | None:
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


# ------------------------------------------------------------------ outlook
# What the Forecast page shows: this month against what's usual for you by the same day,
# with a range rather than one number, and only once there's enough history to mean it.

MIN_LOGGING_DAYS = 14        # no forecast at all before the first expense is this many days back... (2.1)
MIN_ACTIVE_DAYS = 7          # ...and there are expenses on this many different days: a span isn't two expenses
PACE_DAYS = 28               # "your pace" looks back this far: four whole weeks, so every weekday counts equally
MIN_COMPLETE_MONTHS = 2      # before this, no "usual" range and no next month (2.1, 2.6)
LATE_START_DAY = 7           # a first month that started after this day is partial (2.3)


def complete_months(df: pd.DataFrame, today, n: int = HISTORY_MONTHS) -> list:
    """The last `n` logged months before this one that are complete enough to learn from.
    The first month is left out when logging started part-way through it."""
    today = _today(today)
    if df.empty:
        return []
    first = df["date"].min()
    months = sorted({m for m in df["date"].dt.to_period("M") if m < today.to_period("M")})
    if months and months[0] == first.to_period("M") and first.day > LATE_START_DAY:
        months = months[1:]
    return months[-n:]


def readiness(df: pd.DataFrame, today=None) -> dict:
    """Whether enough spending is logged to say anything about it: the first expense at least
    MIN_LOGGING_DAYS back, and expenses on at least MIN_ACTIVE_DAYS different days. It counts the
    dates expenses are for, not when they were typed in, so what you add from before you started
    counts in full.

    Returns ready, span (days from the first expense to today), active (days with an expense),
    expenses, first, and days_to_go: how long until ready if something is logged every day from
    today. It can be 0 while not ready, when today's own spending is what's missing."""
    today = _today(today)
    df = df[df["date"].notna() & (df["date"].dt.normalize() <= today)] if not df.empty else df
    if df.empty:
        return {"ready": False, "span": 0, "active": 0, "expenses": 0, "first": None,
                "days_to_go": MIN_LOGGING_DAYS - 1}
    days = df["date"].dt.normalize()
    first = days.min()
    span = int((today - first).days) + 1
    active = int(days.nunique())
    # Logging every day from now on: each day adds one to both, and today adds one if it's still empty.
    active_wait = max(0, MIN_ACTIVE_DAYS - active - (0 if bool((days == today).any()) else 1))
    ready = span >= MIN_LOGGING_DAYS and active >= MIN_ACTIVE_DAYS
    return {"ready": ready, "span": span, "active": active, "expenses": len(df), "first": first,
            "days_to_go": 0 if ready else max(MIN_LOGGING_DAYS - span, active_wait)}


def _cumulative(rows: pd.DataFrame, month: pd.Period, length: int) -> list[float]:
    """Running total by day of month, day 1 to `length` (shorter months hold their last value)."""
    by_day = rows.groupby(rows["date"].dt.day)["amount"].sum()
    out, total = [], 0.0
    for day in range(1, length + 1):
        if day <= month.days_in_month:
            total += float(by_day.get(day, 0.0))
        out.append(total)
    return out


def _quantiles(values: list[float]) -> tuple[float, float, float]:
    s = pd.Series(values, dtype=float)
    return float(s.quantile(0.25)), float(s.median()), float(s.quantile(0.75))


def month_outlook(df: pd.DataFrame, today=None) -> dict:
    """Everything the Forecast page needs about the current month.

    `stage` says how much can honestly be said:
      "empty"    nothing logged yet
      "learning" not enough logged yet (see readiness): no forecast, just progress
      "pace"     enough days, but under MIN_COMPLETE_MONTHS full months: projection from your own
                 pace over the last PACE_DAYS days, or since you started (2.2), no usual range
      "usual"    the full picture: this month against your usual range, day by day
    One-off purchases (see one_off_mask) are counted in totals but left out of every "usual".
    """
    today = _today(today)
    month = today.to_period("M")
    dim, day = month.days_in_month, today.day
    if df.empty:
        return {"stage": "empty", "month": month}
    df = df[df["date"] <= today]
    ready = readiness(df, today)
    first = df["date"].min()
    one_off = one_off_mask(df)
    regular, extra = df[~one_off], df[one_off]
    this = df[df["date"].dt.to_period("M") == month]
    this_regular = regular[regular["date"].dt.to_period("M") == month]
    this_extra = extra[extra["date"].dt.to_period("M") == month]
    so_far = _cumulative(this_regular, month, day)
    out = {
        "month": month, "day": day, "days_in_month": dim, "days_left": dim - day,
        "logging_days": ready["span"], "readiness": ready, "first": first,
        # To the paisa: the two are summed in a different order, so without rounding they differ by a
        # sliver even with no one-offs, and "spent - spent_regular" showed a "+ ₹0 One-offs" figure.
        "spent": round(float(this["amount"].sum()), 2), "spent_regular": round(so_far[-1], 2) if so_far else 0.0,
        "one_offs": this_extra.sort_values("amount", ascending=False),
        "curve": so_far,
    }
    if not ready["ready"]:
        return {**out, "stage": "learning", "days_to_go": ready["days_to_go"]}

    def basis(since) -> dict:                       # what a figure is worked out from, to say so
        return {"expenses": int((df["date"].dt.normalize() >= since).sum()), "since": since}

    history = complete_months(df, today)
    if len(history) < MIN_COMPLETE_MONTHS:
        # Your regular spending a day over the last four weeks, or since you started if that's sooner:
        # days before this month count too, so the 2nd of a month isn't a forecast from two days.
        since = max(today - pd.Timedelta(days=PACE_DAYS - 1), first.normalize())
        days_on = (today - since).days + 1
        daily = float(regular.loc[regular["date"].dt.normalize() >= since, "amount"].sum()) / days_on
        mid = out["spent"] + daily * (dim - day)
        return {**out, "stage": "pace", "months_needed": MIN_COMPLETE_MONTHS - len(history),
                "end": {"low": mid, "mid": mid, "high": mid}, "daily": daily, "pace_since": since,
                "basis": basis(since)}

    curves = {m: _cumulative(regular[regular["date"].dt.to_period("M") == m], m, dim) for m in history}
    band = [_quantiles([c[i] for c in curves.values()]) for i in range(dim)]
    remaining = [c[-1] - c[day - 1] for c in curves.values()]      # what's usually still to come
    r_low, r_mid, r_high = _quantiles(remaining)
    totals = [c[-1] for c in curves.values()]
    t_low, t_mid, t_high = _quantiles(totals)
    base = out["spent"]
    by_cat = []
    for cat, rows in regular.groupby("category"):
        cat_curves = [_cumulative(rows[rows["date"].dt.to_period("M") == m], m, dim) for m in history]
        usual_now = float(pd.Series([c[day - 1] for c in cat_curves]).median())
        now = float(this_regular[this_regular["category"] == cat]["amount"].sum())
        c_low, c_mid, c_high = _quantiles([c[-1] - c[day - 1] for c in cat_curves])   # still to come (2.7)
        n_low, n_mid, n_high = _quantiles([c[-1] for c in cat_curves])
        by_cat.append({"category": cat, "now": now, "usual": usual_now, "gap": now - usual_now,
                       "end": {"low": now + c_low, "mid": now + c_mid, "high": now + c_high},
                       "next": {"low": n_low, "mid": n_mid, "high": n_high}})
    return {
        **out, "stage": "usual", "months": history, "basis": basis(history[0].start_time),
        "band": band,                                   # (low, mid, high) running total for each day
        "usual_now": band[day - 1][1], "gap_now": out["spent_regular"] - band[day - 1][1],
        "end": {"low": base + r_low, "mid": base + r_mid, "high": base + r_high},
        "usual_total": {"low": t_low, "mid": t_mid, "high": t_high},
        "next": {"low": t_low, "mid": t_mid, "high": t_high, "month": month + 1},
        "categories": sorted(by_cat, key=lambda c: -abs(c["gap"])),
    }
