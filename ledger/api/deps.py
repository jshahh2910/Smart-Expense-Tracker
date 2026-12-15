"""Request plumbing: a database session per request, the signed-in user, the client's address."""

from __future__ import annotations

import ipaddress
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ledger import config
from ledger.services import security
from ledger.store import database
from ledger.store.models import LoginSession, User, utcnow

COOKIE = "ledger_session"
CLIENT_HEADER = "X-Ledger-Client"      # browsers can't send this cross-site without CORS: CSRF protection
IDLE = timedelta(days=14)               # 7.9: a device unused this long is signed out


def get_db() -> Iterator[Session]:
    db = database.new_session()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def client_ip(request: Request) -> str:
    """The visitor's address. X-Forwarded-For is believed only from a trusted proxy (7.11)."""
    peer = request.client.host if request.client else ""
    trusted = config.settings().trusted_proxies
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd and peer in trusted:
        for part in reversed([p.strip() for p in fwd.split(",")]):
            try:
                ipaddress.ip_address(part)
            except ValueError:
                continue
            if part not in trusted:
                return part
    return peer


def device_name(request: Request) -> str:
    ua = request.headers.get("user-agent", "")
    os_ = next((n for k, n in [("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                               ("Mac OS", "macOS"), ("Windows", "Windows"), ("Linux", "Linux")] if k in ua), "")
    app = next((n for k, n in [("Expo", "Ledger app"), ("Edg/", "Edge"), ("Chrome", "Chrome"),
                               ("Firefox", "Firefox"), ("Safari", "Safari")] if k in ua), "")
    return " on ".join(x for x in (app, os_) if x) or "Unknown device"


def _token(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    token = request.cookies.get(COOKIE)
    if token and request.method not in ("GET", "HEAD", "OPTIONS") and not request.headers.get(CLIENT_HEADER):
        raise HTTPException(403, "Missing client header.")
    return token


def current_session(request: Request, db: Session = Depends(get_db)) -> LoginSession:
    token = _token(request)
    if not token:
        raise HTTPException(401, "Sign in to continue.")
    s = db.scalar(select(LoginSession).where(LoginSession.token_hash == security.token_hash(token)))
    now = utcnow()
    if s is None or s.expires_at < now or s.last_seen_at < now - IDLE:
        if s is not None:
            db.delete(s)
        raise HTTPException(401, "Your session has ended. Sign in again.")
    if now - s.last_seen_at > timedelta(minutes=5):
        s.last_seen_at = now
    request.state.session = s
    return s


def current_user(s: LoginSession = Depends(current_session), db: Session = Depends(get_db)) -> User:
    user = db.get(User, s.user_id)
    if user is None:
        raise HTTPException(401, "Sign in to continue.")
    return user


def today_for(user: User) -> date:
    """The user's own today, in their timezone (1.4)."""
    try:
        tz = ZoneInfo(user.timezone)
    except Exception:
        tz = ZoneInfo(config.settings().default_tz)
    return datetime.now(tz).date()
