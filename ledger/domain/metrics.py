"""Overview and Analytics numbers as pure functions (10.4).

Every function takes a table of expenses (date, amount, category, payment_method, description)
and the user's own `today`, and returns plain data the API sends as JSON.
"""

from __future__ import annotations

import pandas as pd

from ledger.domain.forecast import _today, one_off_mask


def period_range(period: str, today=None) -> tuple[pd.Timestamp, pd.Timestamp, pd.Timestamp, pd.Timestamp]:
    """(start, end, previous start, previous end) for month | 3m | 6m | year, counted back from today (1.6, 1.7)."""
    today = _today(today)
    month = today.to_period("M")
    spans = {"month": 1, "3m": 3, "6m": 6, "year": 12}
    n = spans.get(period, 1)
    start = (month - (n - 1)).start_time
    prev_start = (month - (2 * n - 1)).start_time
    # Like for like: the previous period is cut at the same point (15 Dec is compared with 1-15 Nov,
    # not all of November), capped at that period's own end for short months.
    elapsed = today - start
    prev_end = min(prev_start + elapsed, start - pd.Timedelta(days=1))
    return start, today, prev_start, prev_end


def _between(df: pd.DataFrame, start, end) -> pd.DataFrame:
    return df[(df["date"] >= start) & (df["date"] <= end)]


def tiles(df: pd.DataFrame, period: str = "month", today=None) -> dict:
    """Totals for the period, with the change against the period before it (4.2) and a daily
    average over calendar days elapsed, not days with spending (1.2)."""
    start, end, p_start, p_end = period_range(period, today)
    now, prev = _between(df, start, end), _between(df, p_start, p_end)
    days = int((end - start).days) + 1
    total, before = float(now["amount"].sum()), float(prev["amount"].sum())
    largest = None
    if len(now):
        r = now.loc[now["amount"].idxmax()]
        largest = {"amount": float(r["amount"]), "description": r["description"] or r["category"],
                   "date": r["date"].date().isoformat(), "category": r["category"]}
    return {
        "start": start.date().isoformat(), "end": end.date().isoformat(), "days": days,
        "total": total, "previous": before if len(prev) else None,
        "change": (total - before) / before if before else None,
        "count": int(len(now)), "daily_average": total / days if days else 0.0,
        "typical": float(now["amount"].median()) if len(now) else None,      # 1.9: the median
        "largest": largest,
    }


def categories(df: pd.DataFrame, period: str = "month", today=None) -> list[dict]:
    """Per category, with the change against the previous period leaving out one-offs."""
    start, end, p_start, p_end = period_range(period, today)
    now, prev = _between(df, start, end), _between(df, p_start, p_end)
    total = float(now["amount"].sum()) or 1.0
    off = one_off_mask(df)
    reg_now = now[~off.reindex(now.index, fill_value=False)].groupby("category")["amount"].sum()
    reg_prev = prev[~off.reindex(prev.index, fill_value=False)].groupby("category")["amount"].sum()
    out = []
    for cat, amt in now.groupby("category")["amount"].sum().sort_values(ascending=False).items():
        b, a = float(reg_prev.get(cat, 0.0)), float(reg_now.get(cat, 0.0))
        out.append({"category": cat, "amount": float(amt), "share": float(amt) / total,
                    "count": int((now["category"] == cat).sum()),
                    "previous": b if len(prev) else None,
                    "change": (a - b) / b if b else None})
    return out


def months(df: pd.DataFrame, n: int = 12, today=None) -> list[dict]:
    """Month by month, by category; months with nothing logged are gaps, not zero (1.8)."""
    today = _today(today)
    last = today.to_period("M")
    off = one_off_mask(df)
    per = df["date"].dt.to_period("M")
    out = []
    for m in pd.period_range(last - (n - 1), last, freq="M"):
        rows = df[per == m]
        out.append({
            "month": str(m), "logged": bool(len(rows)),
            "total": float(rows["amount"].sum()) if len(rows) else None,
            "categories": {c: float(v) for c, v in rows.groupby("category")["amount"].sum().items()},
            "one_off": float(rows[off.reindex(rows.index, fill_value=False)]["amount"].sum()),
        })
    first = next((i for i, m in enumerate(out) if m["logged"]), len(out))
    return out[first:]


def payments(df: pd.DataFrame, period: str = "month", today=None) -> list[dict]:
    start, end, _, _ = period_range(period, today)
    now = _between(df, start, end)
    total = float(now["amount"].sum()) or 1.0
    by = now.groupby("payment_method")["amount"].agg(["sum", "count", "median"]).sort_values("sum", ascending=False)
    return [{"method": m, "amount": float(r["sum"]), "share": float(r["sum"]) / total,
             "count": int(r["count"]), "typical": float(r["median"])} for m, r in by.iterrows()]


def month_report(df: pd.DataFrame, month: str) -> dict:
    """One calendar month summed up, against the month before (9.12)."""
    m = pd.Period(month, freq="M")
    per = df["date"].dt.to_period("M")
    now, prev = df[per == m], df[per == m - 1]
    total, before = float(now["amount"].sum()), float(prev["amount"].sum())
    cats = now.groupby("category")["amount"].sum().sort_values(ascending=False)
    pc = prev.groupby("category")["amount"].sum()
    big = now.sort_values("amount", ascending=False).head(3)
    return {
        "month": str(m), "total": total, "count": int(len(now)),
        "previous": before if len(prev) else None,
        "change": (total - before) / before if before else None,
        "daily_average": total / m.days_in_month,
        "categories": [{"category": c, "amount": float(v), "previous": float(pc.get(c, 0.0))} for c, v in cats.items()],
        "largest": [{"description": r["description"] or r["category"], "amount": float(r["amount"]),
                     "date": r["date"].date().isoformat()} for _, r in big.iterrows()],
    }
