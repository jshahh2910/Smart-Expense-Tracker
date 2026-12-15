"""Scheduled work. `python -m ledger.cli jobs` runs everything due, and is safe to run as often as you
like (every 15 minutes is a good rhythm): each job remembers what it already did.

  * recurring    logs recurring expenses and income on their due dates, in each user's own timezone (9.3)
  * reminders    "Anything to log today?" emails at each user's chosen time, only if nothing was logged (9.4)
  * reports      the monthly summary email, early on the 1st, for the month before (9.12)
  * purge        accounts past their 7-day deletion grace, expenses deleted over 30 days ago,
                 expired sessions and links, old rate-limit records (7.13, 5.17, 6.9)
  * backup       a nightly copy of the database, kept LEDGER_BACKUP_KEEP_DAYS days (6.1)
"""

from __future__ import annotations

import datetime as dt
import logging
import shlex
import shutil
import sqlite3
import subprocess
import time
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ledger import config
from ledger.services import mailer, ratelimit
from ledger.store import database
from ledger.store.models import (
    EmailToken,
    Expense,
    Income,
    LoginSession,
    RecurringRule,
    TwoFactorChallenge,
    User,
    utcnow,
)

log = logging.getLogger("ledger.jobs")


def _now_for(user: User) -> dt.datetime:
    try:
        return dt.datetime.now(ZoneInfo(user.timezone))
    except Exception:
        return dt.datetime.now(ZoneInfo(config.settings().default_tz))


def recurring(db: Session) -> int:
    from ledger.api.routes.plans import run_rule

    made = 0
    for user in db.scalars(select(User).where(User.delete_after.is_(None))):
        today = _now_for(user).date()
        if user.recurring_checked_on == today:
            continue
        for r in db.scalars(select(RecurringRule).where(RecurringRule.user_id == user.id,
                                                        RecurringRule.paused.is_(False),
                                                        RecurringRule.next_date <= today)):
            made += run_rule(db, r, today)
        user.recurring_checked_on = today
        db.commit()
    return made


def reminders(db: Session) -> int:
    sent = 0
    for user in db.scalars(select(User).where(User.reminder_enabled.is_(True), User.reminder_email.is_(True),
                                              User.email_verified_at.is_not(None), User.delete_after.is_(None))):
        now = _now_for(user)
        today = now.date()
        if user.reminded_on == today or now.strftime("%H:%M") < user.reminder_time:
            continue
        logged = db.scalar(select(Expense.id).where(Expense.user_id == user.id, Expense.date == today).limit(1))
        user.reminded_on = today
        if logged is None:
            mailer.reminder(user.email, user.name)
            sent += 1
        db.commit()
    return sent


def report_lines(db: Session, user: User, month: str) -> list[str]:
    from ledger.api.routes.analytics import frame
    from ledger.domain.metrics import month_report
    from ledger.domain.money import fmt, to_minor

    r = month_report(frame(db, user), month)
    if not r["count"]:
        return []

    def money(v: float) -> str:
        return fmt(to_minor(v, user.currency), user.currency)

    lines = [f"You spent {money(r['total'])} across {r['count']} expenses, about {money(r['daily_average'])} a day."]
    if r["change"] is not None and abs(r["change"]) >= 0.05:
        lines.append(f"That's {abs(r['change']) * 100:.0f}% {'more' if r['change'] > 0 else 'less'} than the month before.")
    for c in r["categories"][:3]:
        lines.append(f"{c['category']}: {money(c['amount'])}")
    if r["largest"]:
        b = r["largest"][0]
        lines.append(f"Biggest: {b['description']}, {money(b['amount'])}.")
    return lines


def reports(db: Session) -> int:
    sent = 0
    for user in db.scalars(select(User).where(User.monthly_report.is_(True), User.email_verified_at.is_not(None),
                                              User.delete_after.is_(None))):
        now = _now_for(user)
        last = (now.date().replace(day=1) - dt.timedelta(days=1))
        month = last.strftime("%Y-%m")
        if user.reported_month == month or now.hour < 8:
            continue
        lines = report_lines(db, user, month)
        user.reported_month = month
        if lines:
            mailer.monthly_report(user.email, user.name, last.strftime("%B"), lines,
                                  f"{config.settings().app_url}/report/{month}")
            sent += 1
        db.commit()
    return sent


def purge(db: Session) -> dict:
    now = utcnow()
    s = config.settings()
    gone = 0
    for user in db.scalars(select(User).where(User.delete_after.is_not(None), User.delete_after <= now)):
        folder = s.receipts_dir / str(user.id)
        shutil.rmtree(folder, ignore_errors=True)
        db.delete(user)          # everything else goes with it (ON DELETE CASCADE)
        gone += 1
    old = now - dt.timedelta(days=30)
    for e in db.scalars(select(Expense).where(Expense.deleted_at.is_not(None), Expense.deleted_at < old)):
        if e.receipt:
            (s.receipts_dir / str(e.user_id) / e.receipt).unlink(missing_ok=True)
        db.delete(e)
    db.execute(delete(Income).where(Income.deleted_at.is_not(None), Income.deleted_at < old))
    db.execute(delete(LoginSession).where(LoginSession.expires_at < now))
    db.execute(delete(EmailToken).where(EmailToken.expires_at < now - dt.timedelta(days=1)))
    db.execute(delete(TwoFactorChallenge).where(TwoFactorChallenge.expires_at < now))
    rate = ratelimit.purge(db)
    db.commit()
    return {"accounts": gone, "rate_events": rate}


def backup(force: bool = False) -> str | None:
    """SQLite: an online copy (safe while the app runs). Postgres: pg_dump. Then old copies are pruned
    and, if LEDGER_BACKUP_COPY_COMMAND is set, the new file is copied off the machine."""
    s = config.settings()
    s.backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d")
    existing = list(s.backup_dir.glob(f"ledger-{stamp}.*"))
    if existing and not force:
        return None
    url = s.database_url
    if url.startswith("sqlite:///"):
        target = s.backup_dir / f"ledger-{stamp}.db"
        src = sqlite3.connect(url.split("///", 1)[1])
        dst = sqlite3.connect(target)
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
    else:
        target = s.backup_dir / f"ledger-{stamp}.dump"
        pg_url = url.replace("postgresql+psycopg://", "postgresql://")
        subprocess.run(["pg_dump", "--format=custom", f"--file={target}", pg_url], check=True)
    target.chmod(0o600)
    cutoff = time.time() - s.backup_keep_days * 86400
    for old in s.backup_dir.glob("ledger-*"):
        if old.stat().st_mtime < cutoff:
            old.unlink()
    if s.backup_copy_command:
        cmd = s.backup_copy_command.replace("{file}", shlex.quote(str(target)))
        subprocess.run(cmd, shell=True, check=True)
    log.info("backup written", extra={"file": target.name})
    return str(target)


def run_all() -> dict:
    out: dict = {}
    for name, job in (("recurring", recurring), ("reminders", reminders), ("reports", reports), ("purge", purge)):
        try:
            with database.session_scope() as db:
                out[name] = job(db)
        except Exception:
            log.exception("job failed", extra={"job": name})
            out[name] = "failed"
    try:
        out["backup"] = backup()
    except Exception:
        log.exception("job failed", extra={"job": "backup"})
        out["backup"] = "failed"
    return out
