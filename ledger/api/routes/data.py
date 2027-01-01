"""Your data in and out: import with a preview (9.2, 1.11, 1.12), export (6.2), receipt photos (5.16),
and deleting the account with a 7-day grace period (7.13)."""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import secrets
import zipfile

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ledger import config
from ledger.api.deps import COOKIE, current_session, current_user, get_db, today_for
from ledger.api.routes.auth import log
from ledger.domain import categorize, imports
from ledger.domain.money import MAX_AMOUNT, clean_text, to_major, to_minor
from ledger.services import mailer, security, telemetry
from ledger.store.models import (
    Account,
    Budget,
    Category,
    Expense,
    Goal,
    Income,
    LoginSession,
    Person,
    RecurringRule,
    SecurityEvent,
    User,
    utcnow,
)

router = APIRouter(tags=["data"])
MAX_UPLOAD = 10 * 1024 * 1024
GRACE = dt.timedelta(days=7)


async def _read(file: UploadFile, limit: int) -> bytes:
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"That file is over {limit // (1024 * 1024)} MB.")
    return data


# ------------------------------------------------------------------ import

@router.post("/import/preview")
async def import_preview(file: UploadFile = File(...), mapping: str = Form(""), date_order: str = Form(""),
                         spending_sign: str = Form(""), user: User = Depends(current_user),
                         db: Session = Depends(get_db)) -> dict:
    """What would be imported, row by row, before anything is saved. Send `mapping` (JSON) to correct
    which column is which; duplicates of rows already imported are marked and won't be added again."""
    data = await _read(file, MAX_UPLOAD)
    try:
        table = imports.read_table(data, file.filename or "upload.csv")
        cols = [str(c) for c in table.columns]
        m = imports.guess_mapping(cols)
        if mapping:
            given = json.loads(mapping)
            m.update({k: v for k, v in given.items() if k in imports.FIELDS and (v is None or v in cols)})
        parsed = imports.parse(table, m, date_order or None, today_for(user), spending_sign or None)
    except imports.ImportProblem as e:
        raise HTTPException(422, str(e))
    except json.JSONDecodeError:
        raise HTTPException(422, "Bad column choice.")
    cats = {c.name.lower(): c.id for c in db.scalars(select(Category).where(Category.user_id == user.id))}
    names = {v: k for k, v in cats.items()}
    accts = {a.name.lower(): a.id for a in db.scalars(select(Account).where(Account.user_id == user.id))}
    hist = [(d, names.get(c, "")) for d, c in db.execute(select(Expense.description, Expense.category_id).where(
        Expense.user_id == user.id).order_by(Expense.created_at.desc()).limit(500))]
    keys = [r["key"] for r in parsed["rows"]]
    have = set()
    for model in (Expense, Income):
        for i in range(0, len(keys), 500):
            have |= set(db.scalars(select(model.import_key).where(model.user_id == user.id,
                                                                  model.import_key.in_(keys[i:i + 500]))))
    for r in parsed["rows"]:
        r["duplicate"] = r["key"] in have
        if r["kind"] == "expense":
            g = cats.get(r["category"].lower())
            if g is None:                       # guessed: one of the newer categories falls back to its old home
                guess = categorize.guess(r["description"], hist)
                if guess and guess.lower() not in cats:
                    guess = categorize.FOLDS_INTO.get(guess)
                g = cats.get(guess.lower()) if guess else None
            r["category_id"] = g
        r["account_id"] = accts.get(r["payment"].lower())
    return {"columns": cols, "mapping": m, "sample": table.head(5).fillna("").astype(str).values.tolist(), **parsed}


class ImportRow(BaseModel):
    key: str = Field(max_length=80)
    date: dt.date
    amount: float = Field(gt=0, le=MAX_AMOUNT)
    kind: str = Field(pattern="^(expense|income)$")
    description: str = Field(default="", max_length=120)
    category_id: int | None = None
    account_id: int | None = None


class ImportCommit(BaseModel):
    rows: list[ImportRow] = Field(max_length=imports.MAX_ROWS)


@router.post("/import/commit")
def import_commit(body: ImportCommit, request: Request, user: User = Depends(current_user),
                  db: Session = Depends(get_db)) -> dict:
    """All rows in one transaction: it all goes in, or none of it does. Rows already imported are skipped."""
    cats = set(db.scalars(select(Category.id).where(Category.user_id == user.id)))
    other = db.scalar(select(Category.id).where(Category.user_id == user.id, Category.name == "Other"))
    accts = set(db.scalars(select(Account.id).where(Account.user_id == user.id)))
    keys = [r.key for r in body.rows]
    have: set[str] = set()
    for model in (Expense, Income):
        for i in range(0, len(keys), 500):
            have |= set(db.scalars(select(model.import_key).where(model.user_id == user.id,
                                                                  model.import_key.in_(keys[i:i + 500]))))
    added = {"expense": 0, "income": 0}
    skipped = 0
    for r in body.rows:
        if r.key in have or not r.key.startswith("imp:"):
            skipped += 1
            continue
        have.add(r.key)
        m = to_minor(r.amount, user.currency)
        common = dict(user_id=user.id, amount_minor=m, original_minor=m, currency=user.currency, date=r.date,
                      description=clean_text(r.description, 120), import_key=r.key,
                      account_id=r.account_id if r.account_id in accts else None)
        if r.kind == "expense":
            cid = r.category_id if r.category_id in cats else other
            if cid is None:
                raise HTTPException(422, "Pick a category for every expense.")
            db.add(Expense(category_id=cid, **common))
        else:
            db.add(Income(**common))
        added[r.kind] += 1
    telemetry.track(user.id, "imported", count=added["expense"] + added["income"])
    log(db, user.id, "imported", request, f"{added['expense']} expenses, {added['income']} income")
    return {"added": added, "skipped": skipped}


# ------------------------------------------------------------------ export

def _csv(header: list[str], rows) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for row in rows:
        # Spreadsheet formula injection: a cell starting with = + - @ is shown as text.
        w.writerow([("'" + v) if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v for v in row])
    return buf.getvalue()


@router.get("/export")
def export(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    """Everything stored about you, as a ZIP of CSV files plus one JSON file (6.2, DPDP right of access)."""
    cur = user.currency
    cats = {c.id: c.name for c in db.scalars(select(Category).where(Category.user_id == user.id))}
    accts = {a.id: a.name for a in db.scalars(select(Account).where(Account.user_id == user.id))}
    exp = db.scalars(select(Expense).where(Expense.user_id == user.id, Expense.deleted_at.is_(None))
                     .order_by(Expense.date)).all()
    inc = db.scalars(select(Income).where(Income.user_id == user.id, Income.deleted_at.is_(None))
                     .order_by(Income.date)).all()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("expenses.csv", _csv(
            ["date", "time", "amount", "my_share", "currency", "amount_paid", "category", "account",
             "description", "note", "tags"],
            [[e.date.isoformat(), e.time.isoformat("minutes") if e.time else "", to_major(e.amount_minor, cur),
              to_major(e.my_share_minor, cur) if e.my_share_minor is not None else "", e.currency,
              to_major(e.original_minor, e.currency), cats.get(e.category_id, ""), accts.get(e.account_id, ""),
              e.description, e.note, e.tags] for e in exp]))
        z.writestr("income.csv", _csv(["date", "amount", "account", "description"],
                                      [[i.date.isoformat(), to_major(i.amount_minor, cur), accts.get(i.account_id, ""),
                                        i.description] for i in inc]))
        z.writestr("account.json", json.dumps({
            "name": user.name, "email": user.email, "created": user.created_at.isoformat(), "currency": cur,
            "timezone": user.timezone,
            "categories": [{"name": c.name, "color": c.color, "parent": cats.get(c.parent_id)}
                           for c in db.scalars(select(Category).where(Category.user_id == user.id))],
            "accounts": list(accts.values()),
            "people": [p.name for p in db.scalars(select(Person).where(Person.user_id == user.id))],
            "budgets": [{"category": cats.get(b.category_id, "Overall"), "amount": to_major(b.amount_minor, cur)}
                        for b in db.scalars(select(Budget).where(Budget.user_id == user.id))],
            "recurring": [{"description": r.description, "amount": to_major(r.amount_minor, cur), "kind": r.kind,
                           "frequency": r.frequency, "next": r.next_date.isoformat()}
                          for r in db.scalars(select(RecurringRule).where(RecurringRule.user_id == user.id))],
            "goals": [{"name": g.name, "target": to_major(g.target_minor, cur),
                       "saved": to_major(sum(e.amount_minor for e in g.entries), cur)}
                      for g in db.scalars(select(Goal).where(Goal.user_id == user.id))],
            "security_log": [{"kind": s.kind, "at": s.at.isoformat(), "device": s.device}
                             for s in db.scalars(select(SecurityEvent).where(SecurityEvent.user_id == user.id))],
        }, indent=2, ensure_ascii=False))
    log(db, user.id, "exported", request)
    telemetry.track(user.id, "exported")
    name = f"ledger-export-{today_for(user).isoformat()}.zip"
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ------------------------------------------------------------------ receipts

SIGNATURES = {b"\xff\xd8\xff": ("jpg", "image/jpeg"), b"\x89PNG\r\n\x1a\n": ("png", "image/png"),
              b"%PDF-": ("pdf", "application/pdf")}


def _kind(data: bytes) -> tuple[str, str] | None:
    for sig, kind in SIGNATURES.items():
        if data.startswith(sig):
            return kind
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    if data[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftyphevc"):
        return "heic", "image/heic"
    return None


def _expense(db: Session, user: User, eid: str) -> Expense:
    e = db.get(Expense, eid)
    if e is None or e.user_id != user.id:
        raise HTTPException(404, "That expense doesn't exist.")
    return e


@router.put("/expenses/{eid}/receipt")
async def put_receipt(eid: str, file: UploadFile = File(...), user: User = Depends(current_user),
                      db: Session = Depends(get_db)) -> dict:
    e = _expense(db, user, eid)
    data = await _read(file, 5 * 1024 * 1024)
    kind = _kind(data)
    if kind is None:
        raise HTTPException(415, "Use a photo (JPEG, PNG, WebP, HEIC) or a PDF.")
    folder = config.settings().receipts_dir / str(user.id)
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{secrets.token_hex(16)}.{kind[0]}"
    (folder / name).write_bytes(data)
    if e.receipt:
        (folder / e.receipt).unlink(missing_ok=True)
    e.receipt, e.updated_at = name, utcnow()
    return {"receipt": True}


@router.get("/expenses/{eid}/receipt")
def get_receipt(eid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    e = _expense(db, user, eid)
    if not e.receipt:
        raise HTTPException(404, "No receipt.")
    path = config.settings().receipts_dir / str(user.id) / e.receipt
    if not path.exists():
        raise HTTPException(404, "No receipt.")
    kind = _kind(path.read_bytes()[:16]) or ("bin", "application/octet-stream")
    return FileResponse(path, media_type=kind[1], headers={"Content-Disposition": "inline"})


@router.delete("/expenses/{eid}/receipt")
def delete_receipt(eid: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    e = _expense(db, user, eid)
    if e.receipt:
        (config.settings().receipts_dir / str(user.id) / e.receipt).unlink(missing_ok=True)
        e.receipt = None
    return {"receipt": False}


# ------------------------------------------------------------------ deleting the account

class Confirm(BaseModel):
    password: str = ""


@router.post("/account/delete")
def request_delete(body: Confirm, request: Request, response: Response, user: User = Depends(current_user),
                   s: LoginSession = Depends(current_session), db: Session = Depends(get_db)) -> dict:
    """Schedules deletion in 7 days and signs out everywhere. Signing in again within the 7 days and
    choosing Keep my account cancels it (7.13)."""
    if user.password_hash and not security.verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Your password isn't right.")
    user.delete_after = utcnow() + GRACE
    log(db, user.id, "deletion_requested", request)
    telemetry.track(user.id, "deletion_requested")
    mailer.deletion_scheduled(user.email, user.name, user.delete_after.strftime("%d %B %Y"))
    db.execute(delete(LoginSession).where(LoginSession.user_id == user.id, LoginSession.id != s.id))
    return {"delete_after": user.delete_after.isoformat()}


@router.post("/account/restore")
def cancel_delete(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    user.delete_after = None
    log(db, user.id, "deletion_cancelled", request)
    return {"status": "kept"}


@router.get("/recently-deleted")
def recently_deleted(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    from ledger.api.routes.expenses import out

    since = utcnow() - dt.timedelta(days=30)
    return [out(e, user.currency) for e in db.scalars(
        select(Expense).where(Expense.user_id == user.id, Expense.deleted_at.is_not(None), Expense.deleted_at >= since)
        .order_by(Expense.deleted_at.desc()).limit(200))]


__all__ = ["router", "COOKIE"]
