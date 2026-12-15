"""What money is organised by: categories (9.7), accounts and wallets (9.10), people to split with (9.8),
plus preferences, onboarding (9.13) and feedback (11.4)."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ledger import config
from ledger.api.deps import current_user, get_db
from ledger.domain.money import SYMBOLS, clean_text, to_major, to_minor
from ledger.services import mailer, ratelimit
from ledger.store.models import Account, Category, Expense, Feedback, Income, Person, Split, User, utcnow

router = APIRouter(tags=["setup"])
COLOR = r"^#[0-9A-Fa-f]{6}$"


def _own(db: Session, user: User, model, oid: int):
    row = db.get(model, oid)
    if row is None or row.user_id != user.id:
        raise HTTPException(404, "Not found.")
    return row


# ------------------------------------------------------------------ categories

class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    color: str = Field(pattern=COLOR)
    icon: str = Field(default="dots", max_length=24)
    parent_id: int | None = None


class CategoryPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=40)
    color: str | None = Field(default=None, pattern=COLOR)
    icon: str | None = Field(default=None, max_length=24)
    position: int | None = None
    archived: bool | None = None


def cat_out(c: Category) -> dict:
    return {"id": c.id, "name": c.name, "color": c.color, "icon": c.icon, "parent_id": c.parent_id,
            "position": c.position, "archived": bool(c.archived_at)}


@router.get("/categories")
def categories(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    return [cat_out(c) for c in db.scalars(select(Category).where(Category.user_id == user.id)
                                           .order_by(Category.position, Category.id))]


def _parent_ok(db: Session, user: User, parent_id: int | None, self_id: int | None = None) -> None:
    if parent_id is None:
        return
    p = _own(db, user, Category, parent_id)
    if p.parent_id is not None or p.id == self_id:
        raise HTTPException(422, "Sub-categories go one level deep.")


@router.post("/categories", status_code=201)
def add_category(body: CategoryIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    _parent_ok(db, user, body.parent_id)
    name = clean_text(body.name, 40)
    if db.scalar(select(Category).where(Category.user_id == user.id, func.lower(Category.name) == name.lower(),
                                        Category.archived_at.is_(None))):
        raise HTTPException(409, "You already have a category with that name.")
    n = db.scalar(select(func.count()).select_from(Category).where(Category.user_id == user.id)) or 0
    c = Category(user_id=user.id, name=name, color=body.color, icon=body.icon, parent_id=body.parent_id, position=n)
    db.add(c)
    db.flush()
    return cat_out(c)


@router.patch("/categories/{cid}")
def edit_category(cid: int, body: CategoryPatch, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    c = _own(db, user, Category, cid)
    for k in ("color", "icon", "position"):
        if getattr(body, k) is not None:
            setattr(c, k, getattr(body, k))
    if body.name is not None:
        c.name = clean_text(body.name, 40)
    if body.archived is not None:
        c.archived_at = utcnow() if body.archived else None
    return cat_out(c)


class Merge(BaseModel):
    into_id: int


@router.post("/categories/{cid}/merge")
def merge_category(cid: int, body: Merge, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Move every expense to another category, then remove this one (a category is never deleted with data in it)."""
    c, into = _own(db, user, Category, cid), _own(db, user, Category, body.into_id)
    if c.id == into.id:
        raise HTTPException(422, "Pick a different category.")
    moved = 0
    for e in db.scalars(select(Expense).where(Expense.user_id == user.id, Expense.category_id == c.id)):
        e.category_id, moved = into.id, moved + 1
    for sub in db.scalars(select(Category).where(Category.parent_id == c.id)):
        sub.parent_id = into.id if into.parent_id is None else None
    db.flush()
    db.delete(c)
    return {"moved": moved}


# ------------------------------------------------------------------ accounts and balances

class AccountIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    kind: str = Field(pattern="^(cash|upi|card|bank|wallet)$")
    opening: float = 0


class AccountPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=40)
    opening: float | None = None
    position: int | None = None
    archived: bool | None = None


@router.get("/accounts")
def accounts(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    """Each account with its balance: opening + income in - expenses out."""
    spent = dict(db.execute(select(Expense.account_id, func.sum(Expense.amount_minor)).where(
        Expense.user_id == user.id, Expense.deleted_at.is_(None), Expense.paid_by_id.is_(None))
        .group_by(Expense.account_id)).all())
    earned = dict(db.execute(select(Income.account_id, func.sum(Income.amount_minor)).where(
        Income.user_id == user.id, Income.deleted_at.is_(None)).group_by(Income.account_id)).all())
    out = []
    for a in db.scalars(select(Account).where(Account.user_id == user.id).order_by(Account.position, Account.id)):
        bal = a.opening_minor + int(earned.get(a.id) or 0) - int(spent.get(a.id) or 0)
        out.append({"id": a.id, "name": a.name, "kind": a.kind, "position": a.position,
                    "archived": bool(a.archived_at), "opening": to_major(a.opening_minor, user.currency),
                    "balance": to_major(bal, user.currency)})
    return out


@router.post("/accounts", status_code=201)
def add_account(body: AccountIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    n = db.scalar(select(func.count()).select_from(Account).where(Account.user_id == user.id)) or 0
    a = Account(user_id=user.id, name=clean_text(body.name, 40), kind=body.kind,
                opening_minor=to_minor(body.opening, user.currency) if body.opening else 0, position=n)
    db.add(a)
    db.flush()
    return {"id": a.id, "name": a.name, "kind": a.kind}


@router.patch("/accounts/{aid}")
def edit_account(aid: int, body: AccountPatch, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    a = _own(db, user, Account, aid)
    if body.name is not None:
        a.name = clean_text(body.name, 40)
    if body.opening is not None:
        a.opening_minor = to_minor(body.opening, user.currency) if body.opening else 0
    if body.position is not None:
        a.position = body.position
    if body.archived is not None:
        a.archived_at = utcnow() if body.archived else None
    return {"id": a.id, "name": a.name, "kind": a.kind, "archived": bool(a.archived_at)}


# ------------------------------------------------------------------ people and who owes what (9.8)

class PersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)


@router.get("/people")
def people(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    """Everyone you split with, and the open balance: positive means they owe you."""
    rows = db.execute(select(Split.person_id, Split.owed_to_me, func.sum(Split.share_minor))
                      .join(Expense, Expense.id == Split.expense_id)
                      .where(Expense.user_id == user.id, Expense.deleted_at.is_(None), Split.settled_at.is_(None))
                      .group_by(Split.person_id, Split.owed_to_me)).all()
    bal: dict[int, int] = {}
    for pid, to_me, s in rows:
        bal[pid] = bal.get(pid, 0) + (int(s) if to_me else -int(s))
    return [{"id": p.id, "name": p.name, "archived": bool(p.archived_at),
             "balance": to_major(bal.get(p.id, 0), user.currency)}
            for p in db.scalars(select(Person).where(Person.user_id == user.id).order_by(Person.name))]


@router.post("/people", status_code=201)
def add_person(body: PersonIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = Person(user_id=user.id, name=clean_text(body.name, 60))
    db.add(p)
    db.flush()
    return {"id": p.id, "name": p.name, "balance": 0}


@router.post("/people/{pid}/settle")
def settle(pid: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    p = _own(db, user, Person, pid)
    rows = db.scalars(select(Split).join(Expense, Expense.id == Split.expense_id).where(
        Expense.user_id == user.id, Split.person_id == p.id, Split.settled_at.is_(None))).all()
    for s in rows:
        s.settled_at = utcnow()
    return {"settled": len(rows)}


# ------------------------------------------------------------------ preferences and onboarding

class Prefs(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    timezone: str | None = Field(default=None, max_length=64)
    currency: str | None = Field(default=None, pattern="^[A-Z]{3}$")
    theme: str | None = Field(default=None, pattern="^(system|light|dark)$")
    compact: bool | None = None
    reminder_enabled: bool | None = None
    reminder_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    reminder_email: bool | None = None
    monthly_report: bool | None = None
    onboarded: bool | None = None


@router.patch("/preferences")
def preferences(body: Prefs, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    from zoneinfo import ZoneInfo

    from ledger.api.routes.auth import me_dict

    data = body.model_dump(exclude_unset=True, exclude_none=True)
    if "timezone" in data:
        try:
            ZoneInfo(data["timezone"])
        except Exception:
            raise HTTPException(422, "Unknown timezone.")
    if "currency" in data and data["currency"] != user.currency:
        has = db.scalar(select(func.count()).select_from(Expense).where(Expense.user_id == user.id))
        if has:
            raise HTTPException(409, "Your home currency can only change before you log anything.")
    if data.pop("onboarded", None):
        user.onboarded_at = user.onboarded_at or utcnow()
    if "name" in data:
        data["name"] = clean_text(data["name"], 60)
    for k, v in data.items():
        setattr(user, k, v)
    return me_dict(user)


@router.get("/currencies")
def currencies() -> list[str]:
    return sorted(SYMBOLS)


# ------------------------------------------------------------------ feedback

class FeedbackIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    platform: str = Field(default="", max_length=16)
    app_version: str = Field(default="", max_length=20)


@router.post("/feedback", status_code=201)
def feedback(body: FeedbackIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    if ratelimit.retry_after(db, f"feedback:{user.id}", 3600, 10):
        raise HTTPException(429, "Thanks, that's plenty for now. Try again in an hour.")
    ratelimit.record(db, f"feedback:{user.id}")
    msg = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", body.message).strip()
    db.add(Feedback(user_id=user.id, message=msg, platform=body.platform, app_version=body.app_version))
    if config.settings().feedback_email:
        mailer.feedback(config.settings().feedback_email, user.email, msg)
    return {"status": "thanks"}
