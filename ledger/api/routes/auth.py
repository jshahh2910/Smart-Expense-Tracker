"""Accounts: sign-up with email verification, sign-in with optional two-factor, password reset,
sign-in by link, devices, and the security log."""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ledger import config
from ledger.api.deps import COOKIE, client_ip, current_session, current_user, device_name, get_db
from ledger.services import mailer, ratelimit, security, telemetry
from ledger.store.models import (
    BackupCode,
    EmailToken,
    LoginSession,
    SecurityEvent,
    TwoFactorChallenge,
    User,
    utcnow,
)
from ledger.store.seed import seed_user

router = APIRouter(prefix="/auth", tags=["auth"])

CHECK_EMAIL = {"status": "check_email", "message": "Check your email to finish."}
FAIL_WINDOW, FAIL_LIMIT = 15 * 60, 5


class SignUp(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    email: str
    password: str = Field(max_length=200)


class SignIn(BaseModel):
    email: str
    password: str = Field(max_length=200)
    remember: bool = True
    client: str = "web"
    captcha: str | None = None


class TwoFactor(BaseModel):
    challenge: str
    code: str = Field(max_length=20)
    client: str = "web"


class TokenIn(BaseModel):
    token: str
    client: str = "web"


class EmailIn(BaseModel):
    email: str


class ResetIn(BaseModel):
    token: str
    password: str = Field(max_length=200)


class PasswordChange(BaseModel):
    current: str
    new: str = Field(max_length=200)


def log(db: Session, user_id: int, kind: str, request: Request | None = None, detail: str = "") -> None:
    db.add(SecurityEvent(user_id=user_id, kind=kind, detail=detail[:300],
                         ip=client_ip(request) if request else "", device=device_name(request) if request else ""))


def _email_token(db: Session, user: User, purpose: str, minutes: int) -> str:
    db.execute(delete(EmailToken).where(EmailToken.user_id == user.id, EmailToken.purpose == purpose))
    token = security.new_token()
    db.add(EmailToken(user_id=user.id, purpose=purpose, token_hash=security.token_hash(token),
                      expires_at=utcnow() + timedelta(minutes=minutes)))
    return token


def _use_token(db: Session, token: str, purpose: str) -> User:
    row = db.scalar(select(EmailToken).where(EmailToken.token_hash == security.token_hash(token),
                                             EmailToken.purpose == purpose))
    if row is None or row.used_at or row.expires_at < utcnow():
        raise HTTPException(400, "This link has expired or was already used. Ask for a new one.")
    row.used_at = utcnow()
    return db.get(User, row.user_id)


def start_session(db: Session, user: User, request: Request, response: Response,
                  client: str = "web", remember: bool = True) -> dict:
    token = security.new_token()
    days = 30 if remember else 1
    db.add(LoginSession(user_id=user.id, token_hash=security.token_hash(token), client=client[:10],
                        device=device_name(request), ip=client_ip(request), remember=remember,
                        expires_at=utcnow() + timedelta(days=days)))
    log(db, user.id, "signed_in", request)
    telemetry.track(user.id, "signed_in", client=client)
    if client == "web":
        response.set_cookie(COOKIE, token, httponly=True, secure=config.settings().cookie_secure,
                            samesite="lax", max_age=days * 86400 if remember else None, path="/")
        return {"status": "signed_in", "user": me_dict(user)}
    return {"status": "signed_in", "token": token, "user": me_dict(user)}


def me_dict(u: User) -> dict:
    return {"id": u.id, "name": u.name, "email": u.email, "currency": u.currency, "timezone": u.timezone,
            "theme": u.theme, "compact": u.compact, "two_factor": bool(u.totp_enabled_at),
            "reminder_enabled": u.reminder_enabled, "reminder_time": u.reminder_time,
            "reminder_email": u.reminder_email, "monthly_report": u.monthly_report,
            "onboarded": bool(u.onboarded_at), "delete_after": u.delete_after.isoformat() if u.delete_after else None}


@router.post("/signup")
def signup(body: SignUp, request: Request, db: Session = Depends(get_db)) -> dict:
    """Always answers "check your email", so sign-up never reveals who has an account (7.10)."""
    ip = client_ip(request)
    if ratelimit.retry_after(db, f"signup:{ip}", 3600, 10):
        raise HTTPException(429, "Too many sign-ups from here. Try again later.")
    ratelimit.record(db, f"signup:{ip}")
    try:
        email = security.check_email(body.email)
    except security.Problem as e:
        raise HTTPException(422, str(e))
    problem = security.password_problem(body.password, email, body.name)
    if problem:
        raise HTTPException(422, problem)
    name = " ".join(body.name.split())[:60]
    user = db.scalar(select(User).where(User.email == email))
    if user is not None and user.email_verified_at:
        mailer.already_registered(email, user.name)
        return CHECK_EMAIL
    if user is None:
        user = User(email=email, name=name, timezone=config.settings().default_tz)
        db.add(user)
        db.flush()
        seed_user(db, user)
    user.name = name
    user.pending_password_hash = security.hash_password(body.password)
    mailer.verify_email(email, name, _email_token(db, user, "verify", 24 * 60))
    return CHECK_EMAIL


@router.post("/verify")
def verify(body: TokenIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    user = _use_token(db, body.token, "verify")
    if user.pending_password_hash:
        user.password_hash, user.pending_password_hash = user.pending_password_hash, None
    user.email_verified_at = user.email_verified_at or utcnow()
    log(db, user.id, "email_verified", request)
    telemetry.track(user.id, "signed_up", client=body.client)
    return start_session(db, user, request, response, body.client)


@router.post("/signin")
def signin(body: SignIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    email, ip = security.normalize_email(body.email), client_ip(request)
    pair, by_ip = f"fail:{email}:{ip}", f"fail-ip:{ip}"          # 7.3: lock the pair, not the email
    wait = max(ratelimit.retry_after(db, pair, FAIL_WINDOW, FAIL_LIMIT),
               ratelimit.retry_after(db, by_ip, FAIL_WINDOW, 30))
    if wait:
        raise HTTPException(429, f"Too many attempts. Try again in {wait // 60 + 1} minutes, "
                                 "or sign in with an email link.", headers={"Retry-After": str(wait)})
    if ratelimit.count(db, pair, FAIL_WINDOW)[0] >= 3 and not security.captcha_ok(body.captcha, ip):
        raise HTTPException(428, "Confirm you're not a robot to keep trying.")
    user = db.scalar(select(User).where(User.email == email))
    if user is not None and not user.email_verified_at and user.pending_password_hash and \
            security.verify_password(body.password, user.pending_password_hash):
        mailer.verify_email(email, user.name, _email_token(db, user, "verify", 24 * 60))
        raise HTTPException(403, "Verify your email first. We've sent a new link.")
    if user is None or not user.password_hash:
        security.burn_time(body.password)
        ok = False
    else:
        ok = security.verify_password(body.password, user.password_hash)
    if not ok:
        ratelimit.record(db, pair, by_ip)
        if user is not None:
            log(db, user.id, "signin_failed", request)
        db.commit()                     # the failure must count even though the request fails
        raise HTTPException(401, "That email and password don't match.")
    ratelimit.clear(db, pair)
    if security.needs_rehash(user.password_hash):
        user.password_hash = security.hash_password(body.password)
    if config.settings().require_verification and not user.email_verified_at:
        mailer.verify_email(email, user.name, _email_token(db, user, "verify", 24 * 60))
        raise HTTPException(403, "Verify your email first. We've sent a new link.")
    if user.totp_enabled_at:
        token = security.new_token()
        db.add(TwoFactorChallenge(user_id=user.id, token_hash=security.token_hash(token), remember=body.remember,
                                  expires_at=utcnow() + timedelta(minutes=10)))
        return {"status": "two_factor", "challenge": token}
    return start_session(db, user, request, response, body.client, body.remember)


@router.post("/signin/two-factor")
def signin_two_factor(body: TwoFactor, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    ch = db.scalar(select(TwoFactorChallenge).where(
        TwoFactorChallenge.token_hash == security.token_hash(body.challenge)))
    if ch is None or ch.expires_at < utcnow() or ch.attempts >= 5:
        raise HTTPException(400, "This sign-in has expired. Start again.")
    user = db.get(User, ch.user_id)
    code = body.code.replace(" ", "").replace("-", "")
    secret = security.decrypt(user.totp_secret or "")
    step = security.totp_step(secret, code, user.totp_last_step) if secret else None
    if step is not None:
        user.totp_last_step = step
    else:
        backup = db.scalar(select(BackupCode).where(BackupCode.user_id == user.id, BackupCode.used_at.is_(None),
                                                    BackupCode.code_hash == security.backup_code_hash(code)))
        if backup is None:
            ch.attempts += 1
            db.commit()
            raise HTTPException(401, "That code didn't work. Check your authenticator app.")
        backup.used_at = utcnow()
        log(db, user.id, "backup_code_used", request)
    remember = ch.remember
    db.delete(ch)
    return start_session(db, user, request, response, body.client, remember)


@router.post("/link")
def email_link(body: EmailIn, request: Request, db: Session = Depends(get_db)) -> dict:
    """Sign in by email link (also the way in when locked out, 7.3)."""
    email = security.normalize_email(body.email)
    if ratelimit.retry_after(db, f"mail:{email}", 3600, 5):
        return CHECK_EMAIL
    ratelimit.record(db, f"mail:{email}")
    user = db.scalar(select(User).where(User.email == email))
    if user is not None and user.email_verified_at:
        mailer.sign_in_link(email, user.name, _email_token(db, user, "signin", 15))
    return CHECK_EMAIL


@router.post("/link/use")
def use_link(body: TokenIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    user = _use_token(db, body.token, "signin")
    if user.totp_enabled_at:
        token = security.new_token()
        db.add(TwoFactorChallenge(user_id=user.id, token_hash=security.token_hash(token),
                                  expires_at=utcnow() + timedelta(minutes=10)))
        return {"status": "two_factor", "challenge": token}
    return start_session(db, user, request, response, body.client)


@router.post("/reset")
def reset_request(body: EmailIn, db: Session = Depends(get_db)) -> dict:
    email = security.normalize_email(body.email)
    if ratelimit.retry_after(db, f"mail:{email}", 3600, 5):
        return CHECK_EMAIL
    ratelimit.record(db, f"mail:{email}")
    user = db.scalar(select(User).where(User.email == email))
    if user is not None:
        mailer.reset_password(email, user.name, _email_token(db, user, "reset", 30))
    return CHECK_EMAIL


@router.post("/reset/use")
def reset_use(body: ResetIn, request: Request, db: Session = Depends(get_db)) -> dict:
    user = _use_token(db, body.token, "reset")
    problem = security.password_problem(body.password, user.email, user.name)
    if problem:
        raise HTTPException(422, problem)
    user.password_hash = security.hash_password(body.password)
    user.email_verified_at = user.email_verified_at or utcnow()
    db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))   # sign out everywhere
    log(db, user.id, "password_reset", request)
    return {"status": "ok"}


@router.post("/signout")
def signout(response: Response, s: LoginSession = Depends(current_session), db: Session = Depends(get_db)) -> dict:
    db.delete(db.merge(s))
    response.delete_cookie(COOKIE, path="/")
    return {"status": "ok"}


@router.get("/me")
def me(user: User = Depends(current_user)) -> dict:
    return me_dict(user)


@router.post("/password")
def change_password(body: PasswordChange, request: Request, user: User = Depends(current_user),
                    s: LoginSession = Depends(current_session), db: Session = Depends(get_db)) -> dict:
    if not security.verify_password(body.current, user.password_hash):
        raise HTTPException(401, "Your current password isn't right.")
    problem = security.password_problem(body.new, user.email, user.name)
    if problem:
        raise HTTPException(422, problem)
    user.password_hash = security.hash_password(body.new)
    db.execute(delete(LoginSession).where(LoginSession.user_id == user.id, LoginSession.id != s.id))
    log(db, user.id, "password_changed", request)
    return {"status": "ok"}


# ------------------------------------------------------------------ two-factor (7.4)

class CodeIn(BaseModel):
    code: str = Field(max_length=20)


@router.post("/two-factor/setup")
def tf_setup(user: User = Depends(current_user)) -> dict:
    secret = security.new_totp_secret()
    user.totp_secret = security.encrypt(secret)
    user.totp_enabled_at = None
    return {"secret": secret, "uri": security.totp_uri(secret, user.email)}


@router.post("/two-factor/enable")
def tf_enable(body: CodeIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    secret = security.decrypt(user.totp_secret or "")
    step = security.totp_step(secret, body.code.replace(" ", ""), None) if secret else None
    if step is None:
        raise HTTPException(400, "That code didn't match. Try the newest code in your app.")
    user.totp_last_step, user.totp_enabled_at = step, utcnow()
    codes = security.new_backup_codes()
    db.execute(delete(BackupCode).where(BackupCode.user_id == user.id))
    db.add_all([BackupCode(user_id=user.id, code_hash=security.backup_code_hash(c)) for c in codes])
    log(db, user.id, "two_factor_on", request)
    return {"backup_codes": codes}


@router.post("/two-factor/disable")
def tf_disable(body: PasswordChange, request: Request, user: User = Depends(current_user),
               db: Session = Depends(get_db)) -> dict:
    if not security.verify_password(body.current, user.password_hash):
        raise HTTPException(401, "Your password isn't right.")
    user.totp_secret = user.totp_enabled_at = user.totp_last_step = None
    db.execute(delete(BackupCode).where(BackupCode.user_id == user.id))
    log(db, user.id, "two_factor_off", request)
    return {"status": "ok"}


# ------------------------------------------------------------------ devices and log (7.9, 7.14)

@router.get("/sessions")
def sessions(s: LoginSession = Depends(current_session), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(LoginSession).where(LoginSession.user_id == s.user_id)
                      .order_by(LoginSession.last_seen_at.desc())).all()
    return [{"id": r.id, "device": r.device, "client": r.client, "last_seen": r.last_seen_at.isoformat(),
             "created": r.created_at.isoformat(), "current": r.id == s.id} for r in rows]


@router.delete("/sessions/{sid}")
def end_session(sid: int, s: LoginSession = Depends(current_session), db: Session = Depends(get_db)) -> dict:
    db.execute(delete(LoginSession).where(LoginSession.id == sid, LoginSession.user_id == s.user_id))
    return {"status": "ok"}


@router.get("/events")
def events(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(SecurityEvent).where(SecurityEvent.user_id == user.id)
                      .order_by(SecurityEvent.at.desc()).limit(100)).all()
    return [{"kind": r.kind, "at": r.at.isoformat(), "device": r.device, "ip": r.ip, "detail": r.detail} for r in rows]
