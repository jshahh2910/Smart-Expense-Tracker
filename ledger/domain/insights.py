"""What the Insights page says, worked out from your expenses.

Every finding here has a minimum amount of evidence behind it, and returns None (or an empty
list) when there isn't enough: Insights says less rather than claim a pattern from one Sunday.
One-off purchases (predictor.one_off_mask) are left out of patterns and comparisons, and
listed on their own.

Pure functions of a table of expenses (date, amount, category, description) and today's date.
"""

from __future__ import annotations

import calendar

import pandas as pd

from ledger.domain.forecast import MIN_ACTIVE_DAYS, _today, complete_months, one_off_mask, readiness  # noqa: F401

MIN_LOGGING_DAYS = 14         # nothing at all before this, nor before MIN_ACTIVE_DAYS days with expenses (readiness)
MIN_HISTORY_MONTHS = 2        # comparisons need this many complete months to compare with
SO_FAR_FROM_DAY = 10          # before this day, compare last month instead of a few days of this one
CHANGE_SHARE = 0.25           # a category change must be this share of its usual...
CHANGE_MIN = 500.0            # ...and at least this many rupees, to be worth saying
WEEKDAY_MIN_WEEKS = 4         # every weekday seen at least this often before naming one
WEEKDAY_LIFT = 1.3            # the top weekday must be this much above the others
REGULAR_MIN_MONTHS = 3        # a cost seen in this many months, at about the same amount, looks regular
UNUSUAL_FACTOR = 3            # this many times the category's typical expense...
UNUSUAL_MIN = 1000.0          # ...and at least this much...
UNUSUAL_MIN_HISTORY = 8       # ...measured against at least this many earlier expenses in it
RECENT_DAYS = 45              # how far back "lately" reaches


def _prepare(df: pd.DataFrame, today) -> tuple[pd.DataFrame, pd.Timestamp]:
    today = _today(today)
    df = df[df["date"].notna() & (df["date"].dt.normalize() <= today)]
    return df, today


def logging_days(df: pd.DataFrame, today=None) -> int:
    df, today = _prepare(df, today)
    return 0 if df.empty else int((today - df["date"].min().normalize()).days) + 1


def _name(row) -> str:
    return (row["description"] or "").strip() or row["category"]


# ------------------------------------------------------------------ what's changed

def changes(df: pd.DataFrame, today=None) -> dict:
    """This month so far against the same point in your usual month, by category.

    Early in a month (before SO_FAR_FROM_DAY) a few days say little, so last month is compared
    with your usual month instead. Returns {"needed": n} until there are MIN_HISTORY_MONTHS
    complete months to compare with.
    """
    df, today = _prepare(df, today)
    if df.empty:
        return {"needed": MIN_HISTORY_MONTHS}
    regular = df[~one_off_mask(df)]
    this_month = today.to_period("M")
    so_far = today.day >= SO_FAR_FROM_DAY
    period = this_month if so_far else this_month - 1
    complete = complete_months(df, today, n=12)
    if not so_far and period not in complete:
        return {"needed": MIN_HISTORY_MONTHS}
    history = [m for m in complete if m < period][-6:]
    if len(history) < MIN_HISTORY_MONTHS:
        return {"needed": MIN_HISTORY_MONTHS - len(history)}

    upto = today.day if so_far else 31
    months = regular["date"].dt.to_period("M")
    days = regular["date"].dt.day

    def spent(mask: pd.Series, month) -> float:
        return float(regular.loc[mask & (months == month) & (days <= upto), "amount"].sum())

    everything = pd.Series(True, index=regular.index)
    now_rows = regular[(months == period) & (days <= upto)]
    total_now = spent(everything, period)
    total_usual = float(pd.Series([spent(everything, m) for m in history]).median())

    cats = []
    for cat in sorted(set(regular["category"])):
        in_cat = regular["category"] == cat
        now = spent(in_cat, period)
        usual = float(pd.Series([spent(in_cat, m) for m in history]).median())
        gap = now - usual
        if abs(gap) < max(CHANGE_SHARE * usual, CHANGE_MIN):
            continue
        rows = now_rows[now_rows["category"] == cat]
        cats.append({"category": cat, "now": now, "usual": usual, "gap": gap, "mostly": _mostly(rows)})
    cats.sort(key=lambda c: -abs(c["gap"]))
    return {
        "period": period, "so_far": so_far, "day": today.day, "months": len(history),
        "total": {"now": total_now, "usual": total_usual, "gap": total_now - total_usual},
        "categories": cats,
    }


def _mostly(rows: pd.DataFrame) -> dict | None:
    """The description behind most of a category's spending, when one stands out."""
    if rows.empty:
        return None
    key = rows["description"].fillna("").str.strip().str.lower()
    named = rows[key != ""]
    if named.empty:
        return None
    by = named.groupby(key[key != ""])["amount"].agg(["sum", "count"]).sort_values("sum", ascending=False)
    top, total = by.iloc[0], float(rows["amount"].sum())
    if total <= 0 or top["sum"] / total < 0.4:
        return None
    latest = named[key[key != ""] == by.index[0]].sort_values("date").iloc[-1]
    return {"name": _name(latest), "count": int(top["count"]), "amount": float(top["sum"])}


# ------------------------------------------------------------------ worth knowing

def unusual(df: pd.DataFrame, today=None) -> list[dict]:
    """Recent expenses well above what you usually spend in that category, and one-offs."""
    df, today = _prepare(df, today)
    if df.empty:
        return []
    since = today - pd.Timedelta(days=RECENT_DAYS)
    off = one_off_mask(df)
    out = []
    for i, r in df[off & (df["date"] >= since)].iterrows():
        out.append({"name": _name(r), "amount": float(r["amount"]), "date": r["date"], "category": r["category"],
                    "kind": "one-off", "times": None})
    regular = df[~off]
    for i, r in regular[regular["date"] >= since].iterrows():
        before = regular[(regular["category"] == r["category"]) & (regular["date"] < r["date"])]
        if len(before) < UNUSUAL_MIN_HISTORY:
            continue
        typical = float(before["amount"].median())
        if typical > 0 and r["amount"] >= max(UNUSUAL_FACTOR * typical, UNUSUAL_MIN):
            out.append({"name": _name(r), "amount": float(r["amount"]), "date": r["date"], "category": r["category"],
                        "kind": "unusual", "times": float(r["amount"]) / typical, "typical": typical})
    return sorted(out, key=lambda u: u["date"], reverse=True)


def regular_costs(df: pd.DataFrame, today=None) -> list[dict]:
    """Costs that come back month after month at about the same amount (rent, Netflix, a gym)."""
    df, today = _prepare(df, today)
    if df.empty:
        return []
    key = df["description"].fillna("").str.strip().str.lower()
    out = []
    for name, rows in df[key != ""].groupby(key[key != ""]):
        months = rows["date"].dt.to_period("M")
        if months.nunique() < REGULAR_MIN_MONTHS:
            continue
        per_month = rows.groupby(months)["amount"].sum()
        typical = float(per_month.median())
        steady = per_month.between(0.85 * typical, 1.15 * typical).mean() >= 0.75
        once_a_month = rows.groupby(months).size().median() <= 1
        recent = rows["date"].max() >= today - pd.Timedelta(days=RECENT_DAYS)
        if steady and once_a_month and recent:
            last = rows.sort_values("date").iloc[-1]
            out.append({"name": _name(last), "amount": typical, "months": int(months.nunique()),
                        "category": last["category"], "day": int(rows["date"].dt.day.median())})
    return sorted(out, key=lambda c: -c["amount"])


def weekday_pattern(df: pd.DataFrame, today=None) -> dict | None:
    """The weekday you spend most on, averaged per occurrence of that weekday (a month with five
    Saturdays doesn't make Saturday look expensive), once every weekday has been seen often enough."""
    df, today = _prepare(df, today)
    if df.empty:
        return None
    regular = df[~one_off_mask(df)]
    days = pd.date_range(df["date"].min().normalize(), today)
    daily = regular.groupby(regular["date"].dt.normalize())["amount"].sum().reindex(days, fill_value=0.0)
    by = daily.groupby(daily.index.dayofweek).agg(["mean", "count"])
    if len(by) < 7 or by["count"].min() < WEEKDAY_MIN_WEEKS:
        return None
    top = int(by["mean"].idxmax())
    others = float(by["mean"].drop(top).mean())
    avg = float(by.at[top, "mean"])
    if others <= 0 or avg < WEEKDAY_LIFT * others:
        return None
    return {"weekday": calendar.day_name[top], "avg": avg, "others": others, "weeks": int(by["count"].min())}


def small_and_often(df: pd.DataFrame, today=None) -> dict | None:
    """The category you spend on most often, when that isn't also the one you spend most on
    (otherwise it's the same fact twice). Over the last 90 days."""
    df, today = _prepare(df, today)
    recent = df[df["date"] >= today - pd.Timedelta(days=90)]
    recent = recent[~one_off_mask(recent)] if len(recent) else recent
    if len(recent) < 10:
        return None
    counts = recent["category"].value_counts()
    amounts = recent.groupby("category")["amount"].sum()
    freq, biggest = counts.index[0], amounts.idxmax()
    if freq == biggest or counts.iloc[0] < 6:
        return None
    rows = recent[recent["category"] == freq]
    return {"category": freq, "count": int(counts.iloc[0]), "of": len(recent), "typical": float(rows["amount"].median()),
            "total": float(rows["amount"].sum()), "biggest": biggest}
