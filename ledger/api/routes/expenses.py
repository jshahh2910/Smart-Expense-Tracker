"""Expenses: add, edit, delete with undo, search and filter, bulk changes, category guesses."""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ledger.api.deps import current_user, get_db, today_for
from ledger.domain import categorize
from ledger.domain.money import MAX_AMOUNT, SYMBOLS, clean_text, convert, to_major, to_minor
from ledger.services import fx, telemetry
from ledger.store.models import Account, Category, Expense, Person, Split, User, utcnow

router = APIRouter(prefix="/expenses", tags=["expenses"])


class SplitIn(BaseModel):
    person_id: int
    amount: float = Field(gt=0, le=MAX_AMOUNT)


class ExpenseIn(BaseModel):
    id: str | None = Field(default=None, max_length=36)       # sent by offline clients; repeat-safe
    amount: float = Field(gt=0, le=MAX_AMOUNT)
    description: str = Field(default="", max_length=120)
    category_id: int
    account_id: int | None = None
    date: dt.date
    time: dt.time | None = None
    note: str = Field(default="", max_length=2000)
    tags: list[str] = []
    currency: str | None = Field(default=None, pattern="^[A-Z]{3}$")
    fx_rate: str | None = None          # home units per unit paid; looked up when left out
    paid_by_id: int | None = None       # someone else paid the whole bill
    splits: list[SplitIn] = Field(default=[], max_length=50)

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[str]) -> list[str]:
        return sorted({t.strip().lower()[:30] for t in v if t.strip()})[:10]


class ExpensePatch(BaseModel):
    amount: float | None = Field(default=None, gt=0, le=MAX_AMOUNT)
    description: str | None = Field(default=None, max_length=120)
    category_id: int | None = None
    account_id: int | None = None
    date: dt.date | None = None
    time: dt.time | None = None
    note: str | None = Field(default=None, max_length=2000)
    tags: list[str] | None = None
    paid_by_id: int | None = None
    splits: list[SplitIn] | None = Field(default=None, max_length=50)


class Bulk(BaseModel):
    ids: list[str] = Field(max_length=500)
    action: str                                   # delete | restore | category
    category_id: int | None = None


def out(e: Expense, cur: str = "INR") -> dict:
    return {"id": e.id, "amount": to_major(e.amount_minor, cur), "amount_minor": e.amount_minor,
            "description": e.description, "category_id": e.category_id, "account_id": e.account_id,
            "date": e.date.isoformat(), "time": e.time.isoformat("minutes") if e.time else None,
            "note": e.note, "tags": [t for t in e.tags.split(",") if t], "currency": e.currency,
            "original": to_major(e.original_minor, e.currency), "fx_rate": e.fx_rate,
            "my_share": to_major(e.my_share_minor, cur) if e.my_share_minor is not None else None,
            "paid_by_id": e.paid_by_id,
            "splits": [{"person_id": s.person_id, "amount": to_major(s.share_minor, cur),
                        "owed_to_me": s.owed_to_me, "settled": bool(s.settled_at)} for s in e.splits],
            "receipt": bool(e.receipt), "recurring_id": e.recurring_id,
            "created_at": e.created_at.isoformat(), "updated_at": e.updated_at.isoformat(),
            "deleted_at": e.deleted_at.isoformat() if e.deleted_at else None}


def _own(db: Session, user: User, model, oid: int | None):
    if oid is None:
        return None
    row = db.get(model, oid)
    if row is None or row.user_id != user.id:
        raise HTTPException(422, f"Unknown {model.__name__.lower()}.")
    return row


def _get(db: Session, user: User, eid: str) -> Expense:
    e = db.get(Expense, eid)
    if e is None or e.user_id != user.id:
        raise HTTPException(404, "That expense doesn't exist.")
    return e


def _apply_split(db: Session, user: User, e: Expense, paid_by_id: int | None, splits: list[SplitIn]) -> None:
    """Shared bills (9.8). You paid: each split is what that person owes you, and your share is the rest.
    Someone else paid (paid_by_id): your share is what you owe them, as one split owed by you."""
    e.splits.clear()
    e.paid_by_id = None
    e.my_share_minor = None
    if paid_by_id is not None:
        _own(db, user, Person, paid_by_id)
        share = sum(to_minor(s.amount, user.currency) for s in splits) if splits else e.amount_minor
        if share > e.amount_minor:
            raise HTTPException(422, "Your share can't be more than the bill.")
        e.paid_by_id, e.my_share_minor = paid_by_id, share
        e.splits.append(Split(person_id=paid_by_id, share_minor=share, owed_to_me=False))
        return
    if not splits:
        return
    owed = 0
    for s in splits:
        _own(db, user, Person, s.person_id)
        m = to_minor(s.amount, user.currency)
        owed += m
        e.splits.append(Split(person_id=s.person_id, share_minor=m, owed_to_me=True))
    if owed >= e.amount_minor:
        raise HTTPException(422, "The shares add up to more than the bill.")
    e.my_share_minor = e.amount_minor - owed


@router.get("")
def list_expenses(q: str = "", category_id: list[int] = Query(default=[]), account_id: list[int] = Query(default=[]),
                  start: dt.date | None = None, end: dt.date | None = None,
                  min_amount: float | None = None, max_amount: float | None = None,
                  sort: str = "date", deleted: bool = False, limit: int = Query(50, le=500), offset: int = 0,
                  user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Search, filter, sort and page (5.10, 5.11, 5.13). Day totals come with the page (5.12)."""
    cond = [Expense.user_id == user.id,
            Expense.deleted_at.is_not(None) if deleted else Expense.deleted_at.is_(None)]
    if q.strip():
        like = f"%{q.strip().lower()}%"
        cond.append(or_(func.lower(Expense.description).like(like), func.lower(Expense.note).like(like),
                        Expense.tags.like(like)))
    if category_id:
        subs = db.scalars(select(Category.id).where(Category.parent_id.in_(category_id))).all()
        cond.append(Expense.category_id.in_([*category_id, *subs]))
    if account_id:
        cond.append(Expense.account_id.in_(account_id))
    if start:
        cond.append(Expense.date >= start)
    if end:
        cond.append(Expense.date <= end)
    if min_amount is not None:
        cond.append(Expense.amount_minor >= to_minor(min_amount, user.currency))
    if max_amount is not None:
        cond.append(Expense.amount_minor <= to_minor(max_amount, user.currency))
    order = {"amount": [Expense.amount_minor.desc()], "amount_asc": [Expense.amount_minor.asc()],
             "oldest": [Expense.date.asc(), Expense.time.asc(), Expense.created_at.asc()]}.get(
        sort, [Expense.date.desc(), Expense.time.desc(), Expense.created_at.desc()])
    total = db.scalar(select(func.count()).select_from(Expense).where(*cond)) or 0
    rows = db.scalars(select(Expense).where(*cond).order_by(*order).limit(limit).offset(offset)).all()
    days = {d.isoformat(): to_major(s, user.currency) for d, s in db.execute(
        select(Expense.date, func.sum(Expense.amount_minor)).where(
            *cond, Expense.date.in_({r.date for r in rows})).group_by(Expense.date))}
    return {"items": [out(r, user.currency) for r in rows], "total": total, "day_totals": days,
            "next_offset": offset + limit if offset + limit < total else None}


@router.post("", status_code=201)
def add(body: ExpenseIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    if body.id:
        existing = db.get(Expense, body.id)
        if existing is not None:
            if existing.user_id != user.id:
                raise HTTPException(409, "Id in use.")
            return out(existing, user.currency)
    _own(db, user, Category, body.category_id)
    _own(db, user, Account, body.account_id)
    if body.date > today_for(user) + dt.timedelta(days=366):
        raise HTTPException(422, "That date is more than a year away.")
    cur = body.currency or user.currency
    if cur not in SYMBOLS:
        raise HTTPException(422, "That currency isn't supported yet.")
    original = to_minor(body.amount, cur)
    rate = None
    if cur != user.currency:
        try:
            rate = fx.clean_rate(body.fx_rate) if body.fx_rate else fx.rate(db, cur, user.currency, body.date)
        except fx.RateUnavailable:
            raise HTTPException(503, "Couldn't get today's exchange rate. Enter the rate yourself.")
        except ValueError as err:
            raise HTTPException(422, str(err))
    minor = convert(original, cur, rate, user.currency) if rate else original
    e = Expense(user_id=user.id, amount_minor=minor, original_minor=original, currency=cur, fx_rate=rate,
                description=clean_text(body.description, 120), note=body.note.strip(), tags=",".join(body.tags),
                category_id=body.category_id, account_id=body.account_id, date=body.date, time=body.time)
    if body.id:
        e.id = body.id
    _apply_split(db, user, e, body.paid_by_id, body.splits)
    db.add(e)
    db.flush()
    telemetry.track(user.id, "expense_added", kind="split" if e.splits else "own",
                    currency="foreign" if rate else "home")
    return out(e, user.currency)


@router.patch("/{eid}")
def edit(eid: str, body: ExpensePatch, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    e = _get(db, user, eid)
    data = body.model_dump(exclude_unset=True)
    if "category_id" in data:
        _own(db, user, Category, data["category_id"])
    if "account_id" in data:
        _own(db, user, Account, data["account_id"])
    if data.get("amount") is not None:
        e.original_minor = to_minor(data.pop("amount"), e.currency)
        e.amount_minor = convert(e.original_minor, e.currency, e.fx_rate, user.currency) if e.fx_rate else e.original_minor
    if "splits" in data or "paid_by_id" in data:
        _apply_split(db, user, e, data.pop("paid_by_id", e.paid_by_id),
                     [SplitIn(**x) for x in data.pop("splits")] if data.get("splits") is not None
                     else [SplitIn(person_id=s.person_id, amount=to_major(s.share_minor, user.currency)) for s in e.splits])
        data.pop("splits", None)
    if "description" in data:
        e.description = clean_text(data.pop("description") or "", 120)
    if "tags" in data:
        e.tags = ",".join(ExpenseIn._tags(data.pop("tags") or []))
    for k, v in data.items():
        if k != "amount" and (v is not None or k in ("time", "account_id")):
            setattr(e, k, v)
    e.updated_at = utcnow()
    return out(e, user.currency)


@router.delete("/{eid}")
def remove(eid: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Soft delete: kept for 30 days in Recently deleted, and Undo restores it unchanged (1.10, 5.17)."""
    e = _get(db, user, eid)
    e.deleted_at = utcnow()
    return {"status": "deleted", "id": e.id}


@router.post("/{eid}/restore")
def restore(eid: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    e = _get(db, user, eid)
    e.deleted_at = None
    return out(e, user.currency)


@router.post("/bulk")
def bulk(body: Bulk, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(Expense).where(Expense.user_id == user.id, Expense.id.in_(body.ids))).all()
    if body.action == "category":
        _own(db, user, Category, body.category_id)
    for e in rows:
        if body.action == "delete":
            e.deleted_at = utcnow()
        elif body.action == "restore":
            e.deleted_at = None
        elif body.action == "category":
            e.category_id, e.updated_at = body.category_id, utcnow()
        else:
            raise HTTPException(422, "Unknown action.")
    return {"changed": len(rows)}


@router.get("/recent")
def recent(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    """Quick-repeat chips (5.7): the most frequent recent descriptions, with their last amount and category."""
    rows = db.scalars(select(Expense).where(Expense.user_id == user.id, Expense.deleted_at.is_(None),
                                            Expense.description != "")
                      .order_by(Expense.date.desc(), Expense.created_at.desc()).limit(200)).all()
    seen: dict[str, dict] = {}
    for e in rows:
        k = e.description.lower()
        if k in seen:
            seen[k]["count"] += 1
        else:
            seen[k] = {"description": e.description, "amount": to_major(e.amount_minor, user.currency),
                       "category_id": e.category_id, "account_id": e.account_id, "count": 1}
    return sorted(seen.values(), key=lambda s: -s["count"])[:8]


@router.get("/guess")
def guess(description: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Suggest a category for a description (1.1): this user's history first, then keyword rules."""
    cats = {c.id: c.name for c in db.scalars(select(Category).where(Category.user_id == user.id))}
    hist = db.execute(select(Expense.description, Expense.category_id).where(
        Expense.user_id == user.id, Expense.deleted_at.is_(None)).order_by(Expense.created_at.desc()).limit(500)).all()
    by_name = {v: k for k, v in cats.items()}
    # A guess of one of the newer categories falls back to the one it used to be part of, if that's all there is.
    name = categorize.fit(categorize.guess(description, [(d, cats.get(c, "")) for d, c in hist]), by_name)
    return {"category_id": by_name.get(name) if name else None}


# Last on purpose: "/{eid}" would otherwise swallow /recent and /guess.
@router.get("/{eid}")
def one(eid: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    return out(_get(db, user, eid), user.currency)
