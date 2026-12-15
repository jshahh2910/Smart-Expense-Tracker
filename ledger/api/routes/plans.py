"""Budgets (9.1), recurring expenses and income (9.3), income and savings rate (9.6), goals (9.11)."""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ledger.api.deps import current_user, get_db, today_for
from ledger.api.routes.setup import _own
from ledger.domain import insights, schedule
from ledger.domain.money import MAX_AMOUNT, clean_text, to_major, to_minor
from ledger.services import telemetry
from ledger.store.models import (
    Account,
    Budget,
    Category,
    Expense,
    Goal,
    GoalEntry,
    Income,
    RecurringRule,
    User,
    utcnow,
)

router = APIRouter(tags=["plans"])
Amount = Field(gt=0, le=MAX_AMOUNT)


def _month_bounds(today: dt.date) -> tuple[dt.date, dt.date]:
    start = today.replace(day=1)
    nxt = schedule.add_period(start, "monthly")
    return start, nxt - dt.timedelta(days=1)


def _spent_by_category(db: Session, user: User, start: dt.date, end: dt.date) -> dict[int, int]:
    share = func.coalesce(Expense.my_share_minor, Expense.amount_minor)
    return {c: int(s) for c, s in db.execute(select(Expense.category_id, func.sum(share)).where(
        Expense.user_id == user.id, Expense.deleted_at.is_(None), Expense.date >= start, Expense.date <= end)
        .group_by(Expense.category_id))}


# ------------------------------------------------------------------ budgets

class BudgetIn(BaseModel):
    category_id: int | None = None          # None: the whole month
    amount: float = Amount


@router.get("/budgets")
def budgets(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    """Every budget with how this month is going ("80% used, 10 days left")."""
    today = today_for(user)
    spent = _spent_by_category(db, user, *_month_bounds(today))
    parents = dict(db.execute(select(Category.id, Category.parent_id).where(Category.user_id == user.id)).all())
    out = []
    for b in db.scalars(select(Budget).where(Budget.user_id == user.id)):
        if b.category_id is None:
            used = sum(spent.values())
        else:
            used = sum(v for c, v in spent.items() if c == b.category_id or parents.get(c) == b.category_id)
        st = schedule.budget_status(b.amount_minor, used, today)
        out.append({"id": b.id, "category_id": b.category_id, **{
            k: to_major(v, user.currency) if k in ("limit", "spent", "left", "per_day_left") else v
            for k, v in st.items()}})
    return sorted(out, key=lambda b: (b["category_id"] is not None, -b["used"]))


@router.put("/budgets", status_code=200)
def set_budget(body: BudgetIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    if body.category_id is not None:
        _own(db, user, Category, body.category_id)
    b = db.scalar(select(Budget).where(Budget.user_id == user.id, Budget.category_id.is_(None)
                                       if body.category_id is None else Budget.category_id == body.category_id))
    if b is None:
        b = Budget(user_id=user.id, category_id=body.category_id, amount_minor=0)
        db.add(b)
    b.amount_minor, b.updated_at = to_minor(body.amount, user.currency), utcnow()
    telemetry.track(user.id, "budget_set", kind="overall" if body.category_id is None else "category")
    db.flush()
    return {"id": b.id, "category_id": b.category_id, "amount": body.amount}


@router.delete("/budgets/{bid}")
def delete_budget(bid: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    db.delete(_own(db, user, Budget, bid))
    return {"status": "deleted"}


# ------------------------------------------------------------------ recurring

class RuleIn(BaseModel):
    kind: str = Field(default="expense", pattern="^(expense|income)$")
    amount: float = Amount
    description: str = Field(min_length=1, max_length=120)
    category_id: int | None = None
    account_id: int | None = None
    frequency: str = Field(default="monthly", pattern="^(weekly|monthly|yearly)$")
    interval: int = Field(default=1, ge=1, le=52)
    start_date: dt.date
    end_date: dt.date | None = None


class RulePatch(BaseModel):
    amount: float | None = Field(default=None, gt=0, le=MAX_AMOUNT)
    description: str | None = Field(default=None, min_length=1, max_length=120)
    category_id: int | None = None
    account_id: int | None = None
    end_date: dt.date | None = None
    paused: bool | None = None


def rule_out(r: RecurringRule, cur: str) -> dict:
    return {"id": r.id, "kind": r.kind, "amount": to_major(r.amount_minor, cur), "description": r.description,
            "category_id": r.category_id, "account_id": r.account_id, "frequency": r.frequency,
            "interval": r.interval, "start_date": r.start_date.isoformat(),
            "end_date": r.end_date.isoformat() if r.end_date else None,
            "next_date": r.next_date.isoformat(), "paused": r.paused}


def run_rule(db: Session, r: RecurringRule, upto: dt.date) -> int:
    """Log every occurrence due up to `upto`. Safe to repeat: each occurrence has its own import key."""
    if r.paused:
        return 0
    made = 0
    for d in schedule.due_dates(r.start_date, r.next_date, r.frequency, r.interval, upto, r.end_date):
        key = f"rule:{r.id}:{d.isoformat()}"
        model = Expense if r.kind == "expense" else Income
        if db.scalar(select(model.id).where(model.user_id == r.user_id, model.import_key == key)) is None:
            fields = dict(user_id=r.user_id, amount_minor=r.amount_minor, original_minor=r.amount_minor,
                          account_id=r.account_id, description=r.description, date=d,
                          recurring_id=r.id, import_key=key)
            if r.kind == "expense":
                if r.category_id is None:
                    continue
                fields["category_id"] = r.category_id
            user = db.get(User, r.user_id)
            fields["currency"] = user.currency if user else "INR"
            db.add(model(**fields))
            made += 1
        r.next_date = schedule.add_period(d, r.frequency, r.interval, r.start_date.day)
    db.flush()
    return made


@router.get("/recurring")
def rules(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    return [rule_out(r, user.currency) for r in db.scalars(
        select(RecurringRule).where(RecurringRule.user_id == user.id).order_by(RecurringRule.next_date))]


@router.post("/recurring", status_code=201)
def add_rule(body: RuleIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    if body.kind == "expense":
        if body.category_id is None:
            raise HTTPException(422, "Pick a category.")
        _own(db, user, Category, body.category_id)
    if body.account_id is not None:
        _own(db, user, Account, body.account_id)
    if body.end_date and body.end_date < body.start_date:
        raise HTTPException(422, "The end date is before the start.")
    r = RecurringRule(user_id=user.id, kind=body.kind, amount_minor=to_minor(body.amount, user.currency),
                      category_id=body.category_id, account_id=body.account_id,
                      description=clean_text(body.description, 120), frequency=body.frequency,
                      interval=body.interval, start_date=body.start_date, end_date=body.end_date,
                      next_date=body.start_date)
    db.add(r)
    db.flush()
    run_rule(db, r, today_for(user))          # anything already due is logged now
    telemetry.track(user.id, "recurring_added", kind=r.kind)
    return rule_out(r, user.currency)


@router.patch("/recurring/{rid}")
def edit_rule(rid: int, body: RulePatch, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Changes apply from the next occurrence; what was already logged stays as it was."""
    r = _own(db, user, RecurringRule, rid)
    data = body.model_dump(exclude_unset=True)
    if data.get("category_id") is not None:
        _own(db, user, Category, data["category_id"])
    if data.get("account_id") is not None:
        _own(db, user, Account, data["account_id"])
    if data.get("amount") is not None:
        r.amount_minor = to_minor(data.pop("amount"), user.currency)
    if data.get("description") is not None:
        r.description = clean_text(data.pop("description"), 120)
    for k, v in data.items():
        if k in ("category_id", "account_id", "end_date", "paused") and (v is not None or k in ("end_date", "account_id")):
            setattr(r, k, v)
    if r.paused is False and r.next_date < today_for(user):
        # Resuming: skip what fell due while paused rather than back-filling it.
        while r.next_date < today_for(user):
            r.next_date = schedule.add_period(r.next_date, r.frequency, r.interval, r.start_date.day)
    return rule_out(r, user.currency)


@router.delete("/recurring/{rid}")
def delete_rule(rid: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    db.delete(_own(db, user, RecurringRule, rid))
    return {"status": "deleted"}


@router.get("/recurring/suggestions")
def suggestions(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    """Costs that already look regular (rent, Netflix) and aren't a recurring rule yet."""
    from ledger.api.routes.analytics import frame

    known = {r.description.lower() for r in db.scalars(select(RecurringRule).where(RecurringRule.user_id == user.id))}
    cats = {c.name: c.id for c in db.scalars(select(Category).where(Category.user_id == user.id,
                                                                    Category.parent_id.is_(None)))}
    return [{"description": c["name"], "amount": round(c["amount"], 2), "category_id": cats.get(c["category"]),
             "day": c["day"], "months": c["months"]}
            for c in insights.regular_costs(frame(db, user), today_for(user)) if c["name"].lower() not in known]


# ------------------------------------------------------------------ income and savings rate

class IncomeIn(BaseModel):
    id: str | None = Field(default=None, max_length=36)
    amount: float = Amount
    description: str = Field(default="", max_length=120)
    account_id: int | None = None
    date: dt.date


def income_out(i: Income, cur: str) -> dict:
    return {"id": i.id, "amount": to_major(i.amount_minor, cur), "description": i.description,
            "account_id": i.account_id, "date": i.date.isoformat(), "recurring_id": i.recurring_id}


@router.get("/income")
def income(start: dt.date | None = None, end: dt.date | None = None,
           user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    cond = [Income.user_id == user.id, Income.deleted_at.is_(None)]
    if start:
        cond.append(Income.date >= start)
    if end:
        cond.append(Income.date <= end)
    return [income_out(i, user.currency) for i in db.scalars(select(Income).where(*cond).order_by(Income.date.desc()))]


@router.post("/income", status_code=201)
def add_income(body: IncomeIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    if body.id and (existing := db.get(Income, body.id)) is not None:
        if existing.user_id != user.id:
            raise HTTPException(409, "Id in use.")
        return income_out(existing, user.currency)
    if body.account_id is not None:
        _own(db, user, Account, body.account_id)
    m = to_minor(body.amount, user.currency)
    i = Income(user_id=user.id, amount_minor=m, original_minor=m, currency=user.currency,
               description=clean_text(body.description, 120), account_id=body.account_id, date=body.date)
    if body.id:
        i.id = body.id
    db.add(i)
    db.flush()
    return income_out(i, user.currency)


@router.delete("/income/{iid}")
def delete_income(iid: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    i = db.get(Income, iid)
    if i is None or i.user_id != user.id:
        raise HTTPException(404, "Not found.")
    i.deleted_at = utcnow()
    return {"status": "deleted"}


@router.get("/savings")
def savings(months: int = 6, user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    """Income, spending and savings rate per month, newest last. The rate is None without income."""
    today = today_for(user)
    start = today.replace(day=1)
    for _ in range(max(1, min(months, 24)) - 1):
        start = (start - dt.timedelta(days=1)).replace(day=1)
    share = func.coalesce(Expense.my_share_minor, Expense.amount_minor)
    spent: dict[str, int] = {}
    for d, s in db.execute(select(Expense.date, share).where(Expense.user_id == user.id,
                                                             Expense.deleted_at.is_(None), Expense.date >= start)):
        spent[d.strftime("%Y-%m")] = spent.get(d.strftime("%Y-%m"), 0) + int(s)
    earned: dict[str, int] = {}
    for d, s in db.execute(select(Income.date, Income.amount_minor).where(
            Income.user_id == user.id, Income.deleted_at.is_(None), Income.date >= start)):
        earned[d.strftime("%Y-%m")] = earned.get(d.strftime("%Y-%m"), 0) + int(s)
    out, m = [], start
    while m <= today:
        k = m.strftime("%Y-%m")
        i, s = earned.get(k, 0), spent.get(k, 0)
        out.append({"month": k, "income": to_major(i, user.currency), "spent": to_major(s, user.currency),
                    "saved": to_major(i - s, user.currency), "rate": (i - s) / i if i else None})
        m = schedule.add_period(m, "monthly")
    return out


# ------------------------------------------------------------------ goals

class GoalIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    target: float = Amount
    deadline: dt.date | None = None
    color: str = Field(default="#0071E3", pattern=r"^#[0-9A-Fa-f]{6}$")


class GoalPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    target: float | None = Field(default=None, gt=0, le=MAX_AMOUNT)
    deadline: dt.date | None = None
    archived: bool | None = None


class EntryIn(BaseModel):
    amount: float = Field(ne=0, ge=-MAX_AMOUNT, le=MAX_AMOUNT)     # negative: taken back out
    date: dt.date
    note: str = Field(default="", max_length=120)


def goal_out(g: Goal, cur: str, today: dt.date) -> dict:
    saved = sum(e.amount_minor for e in g.entries)
    left = max(0, g.target_minor - saved)
    per_month = None
    if g.deadline and left:
        months = max(1, (g.deadline.year - today.year) * 12 + g.deadline.month - today.month)
        per_month = to_major(-(-left // months), cur)
    return {"id": g.id, "name": g.name, "target": to_major(g.target_minor, cur), "saved": to_major(saved, cur),
            "progress": min(1.0, saved / g.target_minor) if g.target_minor else 0, "color": g.color,
            "deadline": g.deadline.isoformat() if g.deadline else None, "per_month_needed": per_month,
            "archived": bool(g.archived_at),
            "entries": [{"id": e.id, "amount": to_major(e.amount_minor, cur), "date": e.date.isoformat(),
                         "note": e.note} for e in g.entries]}


@router.get("/goals")
def goals(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    today = today_for(user)
    return [goal_out(g, user.currency, today) for g in db.scalars(
        select(Goal).where(Goal.user_id == user.id).order_by(Goal.created_at))]


@router.post("/goals", status_code=201)
def add_goal(body: GoalIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    g = Goal(user_id=user.id, name=clean_text(body.name, 60), target_minor=to_minor(body.target, user.currency),
             deadline=body.deadline, color=body.color)
    db.add(g)
    db.flush()
    return goal_out(g, user.currency, today_for(user))


@router.patch("/goals/{gid}")
def edit_goal(gid: int, body: GoalPatch, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    g = _own(db, user, Goal, gid)
    data = body.model_dump(exclude_unset=True)
    if data.get("name"):
        g.name = clean_text(data["name"], 60)
    if data.get("target"):
        g.target_minor = to_minor(data["target"], user.currency)
    if "deadline" in data:
        g.deadline = data["deadline"]
    if data.get("archived") is not None:
        g.archived_at = utcnow() if data["archived"] else None
    return goal_out(g, user.currency, today_for(user))


@router.post("/goals/{gid}/entries", status_code=201)
def add_entry(gid: int, body: EntryIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    g = _own(db, user, Goal, gid)
    amount = to_minor(abs(body.amount), user.currency) * (1 if body.amount > 0 else -1)
    if sum(e.amount_minor for e in g.entries) + amount < 0:
        raise HTTPException(422, "That takes out more than you've saved.")
    g.entries.append(GoalEntry(amount_minor=amount, date=body.date, note=clean_text(body.note, 120)))
    db.flush()
    return goal_out(g, user.currency, today_for(user))


@router.delete("/goals/{gid}")
def delete_goal(gid: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    db.delete(_own(db, user, Goal, gid))
    return {"status": "deleted"}
