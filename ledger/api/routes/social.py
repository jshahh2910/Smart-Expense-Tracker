"""Sign in with Google or Apple. The app gets an ID token from Google or Apple and sends it here; the
server checks its signature, audience and issuer before trusting the email in it.
Needs LEDGER_GOOGLE_CLIENT_IDS / LEDGER_APPLE_CLIENT_IDS. Not yet tested with real credentials (7.16)."""

from __future__ import annotations

from functools import lru_cache

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ledger import config
from ledger.api.deps import get_db
from ledger.api.routes.auth import log, start_session
from ledger.services import security
from ledger.store.models import User, utcnow
from ledger.store.seed import seed_user

router = APIRouter(prefix="/auth", tags=["auth"])

PROVIDERS = {
    "google": ("https://www.googleapis.com/oauth2/v3/certs", ("https://accounts.google.com", "accounts.google.com")),
    "apple": ("https://appleid.apple.com/auth/keys", ("https://appleid.apple.com",)),
}


class IdToken(BaseModel):
    id_token: str = Field(max_length=4096)
    name: str = Field(default="", max_length=60)      # Apple sends the name only once, to the app
    client: str = "web"


@lru_cache(maxsize=2)
def _keys(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url, cache_keys=True, lifespan=3600)


def verify(provider: str, token: str) -> dict:
    s = config.settings()
    audiences = s.google_client_ids if provider == "google" else s.apple_client_ids
    if not audiences:
        raise HTTPException(404, f"Sign in with {provider.title()} isn't set up on this server.")
    url, issuers = PROVIDERS[provider]
    try:
        key = _keys(url).get_signing_key_from_jwt(token).key
        claims = jwt.decode(token, key, algorithms=["RS256"], audience=list(audiences), issuer=list(issuers),
                            options={"require": ["exp", "iat", "sub", "aud", "iss"]})
    except jwt.PyJWTError:
        raise HTTPException(401, "That sign-in didn't work. Try again.")
    verified = claims.get("email_verified") in (True, "true")
    if not claims.get("email") or not verified:
        raise HTTPException(401, "Your account needs a verified email address.")
    return claims


def _signin(provider: str, body: IdToken, request: Request, response: Response, db: Session) -> dict:
    claims = verify(provider, body.id_token)
    col = User.google_sub if provider == "google" else User.apple_sub
    user = db.scalar(select(User).where(col == claims["sub"]))
    email = security.normalize_email(claims["email"])
    if user is None:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            name = " ".join((claims.get("name") or body.name or email.split("@")[0]).split())[:60]
            user = User(email=email, name=name, timezone=config.settings().default_tz)
            db.add(user)
            db.flush()
            seed_user(db, user)
        setattr(user, "google_sub" if provider == "google" else "apple_sub", claims["sub"])
        user.email_verified_at = user.email_verified_at or utcnow()
        user.pending_password_hash = None      # an unverified sign-up's password is dropped: the provider proved the email
        log(db, user.id, f"{provider}_linked", request)
    if user.totp_enabled_at:
        from datetime import timedelta

        from ledger.store.models import TwoFactorChallenge

        token = security.new_token()
        db.add(TwoFactorChallenge(user_id=user.id, token_hash=security.token_hash(token),
                                  expires_at=utcnow() + timedelta(minutes=10)))
        return {"status": "two_factor", "challenge": token}
    return start_session(db, user, request, response, body.client)


@router.post("/google")
def google(body: IdToken, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    return _signin("google", body, request, response, db)


@router.post("/apple")
def apple(body: IdToken, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    return _signin("apple", body, request, response, db)
