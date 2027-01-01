"""Overview, Analytics, Forecast and Insights: the numbers, computed on the server from the
domain functions, so every app shows the same thing."""

from __future__ import annotations

import pandas as pd
from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ledger.api.deps import current_user, get_db, today_for
from ledger.domain import forecast, insights, metrics
from ledger.domain.money import to_major
from ledger.store.models import Account, Category, Expense, RecurringRule, User

router = APIRouter(tags=["analytics"])
PERIOD = Query("month", pattern="^(month|3m|6m|year)$")


def frame(db: Session, user: User) -> pd.DataFrame:
    """The user's expenses as a table: your share, sub-categories rolled up to their parent."""
    cats = {c.id: c for c in db.scalars(select(Category).where(Category.user_id == user.id))}
    accts = {a.id: a.name for a in db.scalars(select(Account).where(Account.user_id == user.id))}
    rows = db.execute(select(Expense.date, Expense.amount_minor, Expense.my_share_minor, Expense.category_id,
                             Expense.account_id, Expense.description).where(
        Expense.user_id == user.id, Expense.deleted_at.is_(None))).all()

    def top(cid: int) -> str:
        c = cats.get(cid)
        while c is not None and c.parent_id and c.parent_id in cats:
            c = cats[c.parent_id]
        return c.name if c else "Other"

    df = pd.DataFrame([{
        "date": pd.Timestamp(r.date), "amount": to_major(r.my_share_minor if r.my_share_minor is not None
                                                         else r.amount_minor, user.currency),
        "category": top(r.category_id), "payment_method": accts.get(r.account_id, "Other"),
        "description": r.description} for r in rows],
        columns=["date", "amount", "category", "payment_method", "description"])
    if df.empty:
        df["date"] = pd.to_datetime(df["date"])
    return df.sort_values("date").reset_index(drop=True)


def _json(v):
    if isinstance(v, dict):
        return {str(k): _json(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_json(x) for x in v]
    if isinstance(v, pd.DataFrame):
        return [_json(r) for r in v.to_dict("records")]
    if isinstance(v, (pd.Timestamp,)):
        return v.date().isoformat()
    if isinstance(v, pd.Period):
        return str(v)
    if hasattr(v, "item"):
        return v.item()
    return v


@router.get("/analytics")
def analytics(period: str = PERIOD, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    df, today = frame(db, user), today_for(user)
    return {"tiles": metrics.tiles(df, period, today), "categories": metrics.categories(df, period, today),
            "months": metrics.months(df, 12, today), "payments": metrics.payments(df, period, today)}


@router.get("/forecast")
def outlook(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """This month against your usual, plus known recurring costs still due this month (2.5)."""
    df, today = frame(db, user), today_for(user)
    out = forecast.month_outlook(df, today)
    out.pop("one_offs", None)
    month_end = pd.Timestamp(today).to_period("M").end_time.date()
    due = db.scalars(select(RecurringRule).where(
        RecurringRule.user_id == user.id, RecurringRule.kind == "expense", RecurringRule.paused.is_(False),
        RecurringRule.next_date > today, RecurringRule.next_date <= month_end)).all()
    out["upcoming"] = [{"description": r.description, "amount": to_major(r.amount_minor, user.currency),
                        "date": r.next_date.isoformat()} for r in due]
    return _json(out)


@router.get("/insights")
def insight_list(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    df, today = frame(db, user), today_for(user)
    return _json({
        "logging_days": insights.logging_days(df, today), "readiness": insights.readiness(df, today),
        "changes": insights.changes(df, today),
        "unusual": insights.unusual(df, today), "regular": insights.regular_costs(df, today),
        "weekday": insights.weekday_pattern(df, today), "often": insights.small_and_often(df, today),
    })


@router.get("/report/{month}")
def report(month: str = Path(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"), user: User = Depends(current_user),
           db: Session = Depends(get_db)) -> dict:
    """One month summed up: the page the monthly email links to (9.12)."""
    from ledger.domain.metrics import month_report

    return month_report(frame(db, user), month)
