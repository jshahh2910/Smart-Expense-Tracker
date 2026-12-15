"""Passwords, tokens, two-factor codes and encryption.

Passwords are hashed with scrypt in the same format as the first version of Ledger, so accounts
moved across keep their passwords. Tokens handed to devices or put in emails are random and only
their SHA-256 is stored. Two-factor secrets are encrypted with a key derived from LEDGER_SECRET_KEY.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import secrets
import time
import urllib.request

import pyotp
from cryptography.fernet import Fernet, InvalidToken

from ledger import config

log = logging.getLogger("ledger.security")

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**15, 8, 1
MIN_PASSWORD, MAX_PASSWORD = 8, 128
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")

COMMON_PASSWORDS = {
    "password", "password1", "password123", "12345678", "123456789", "1234567890", "qwerty123",
    "qwertyuiop", "iloveyou", "11111111", "00000000", "abc12345", "abcd1234", "letmein1",
    "welcome1", "admin123", "sunshine", "football", "baseball", "princess", "superman",
    "trustno1", "passw0rd", "p@ssw0rd", "monkey123", "dragon123", "india123", "qwerty12",
    "1q2w3e4r", "zaq12wsx", "asdfghjk", "87654321", "ledger123", "expenses",
}


class Problem(ValueError):
    """Something to tell the person, worded for them."""


# ------------------------------------------------------------------ passwords

def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P,
                            maxmem=128 * 2**20, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        algo, n, r, p, salt, digest = stored.split("$")
        if algo != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                                maxmem=128 * 2**20, dklen=len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def needs_rehash(stored: str) -> bool:
    return not stored.startswith(f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}$")


_DUMMY: str | None = None


def burn_time(password: str) -> None:
    """The same work as a real check, so timing never reveals whether an email has an account."""
    global _DUMMY
    _DUMMY = _DUMMY or hash_password(secrets.token_hex(8))
    verify_password(password, _DUMMY)


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def check_email(email: str) -> str:
    email = normalize_email(email)
    if len(email) > 254 or not EMAIL_RE.match(email):
        raise Problem("Enter a valid email address, like name@example.com.")
    return email


def pwned_count(password: str, timeout: float = 2.0) -> int | None:
    """How often this password appears in known breaches (Have I Been Pwned), or None if unknown.

    Only the first 5 characters of the password's SHA-1 leave the server (k-anonymity), and
    responses are padded so their size doesn't hint at the answer either.
    """
    if not config.settings().pwned_check:
        return None
    digest = hashlib.sha1(password.encode()).hexdigest().upper()
    prefix, suffix = digest[:5], digest[5:]
    req = urllib.request.Request(f"https://api.pwnedpasswords.com/range/{prefix}",
                                 headers={"Add-Padding": "true", "User-Agent": "Ledger-password-check"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode()
    except Exception as e:                        # the check is a bonus: never block sign-up on it
        log.warning("breached-password check unavailable: %s", type(e).__name__)
        return None
    for line in body.splitlines():
        tail, _, count = line.partition(":")
        if tail == suffix:
            return int(count or 0)
    return 0


def password_problem(password: str, email: str = "", name: str = "") -> str | None:
    if len(password) < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters for your password."
    if len(password) > MAX_PASSWORD:
        return f"Use at most {MAX_PASSWORD} characters for your password."
    low = password.lower()
    if low in COMMON_PASSWORDS or len(set(low)) < 4:
        return "That password is too easy to guess. Try a short phrase only you would know."
    if email and low in {normalize_email(email), normalize_email(email).split("@")[0]}:
        return "Don't use your email address as your password."
    if name and low == name.strip().lower():
        return "Don't use your name as your password."
    seen = pwned_count(password)
    if seen:
        return ("That password has appeared in data breaches on other sites, so it's easy to guess. "
                "Choose a different one.")
    return None


# ------------------------------------------------------------------ tokens

def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ------------------------------------------------------------------ encryption

def _fernet() -> Fernet:
    key = hashlib.sha256(("ledger-fernet:" + config.settings().secret_key).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def decrypt(token: str) -> str | None:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return None


# ------------------------------------------------------------------ two-factor (TOTP, RFC 6238)

def new_totp_secret() -> str:
    return pyotp.random_base32()


def totp_uri(secret: str, email: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name="Ledger")


def totp_step(secret: str, code: str, last_step: int | None, now: float | None = None) -> int | None:
    """The time step this code belongs to if it's valid (allowing one step of clock drift either way)
    and newer than the last code used; None otherwise. Storing the step stops replays."""
    code = re.sub(r"\D", "", code or "")
    if len(code) != 6:
        return None
    now = time.time() if now is None else now
    totp = pyotp.TOTP(secret)
    current = int(now // totp.interval)
    for step in (current, current - 1, current + 1):
        if hmac.compare_digest(totp.generate_otp(step), code):
            if last_step is not None and step <= last_step:
                return None
            return step
    return None


def new_backup_codes(n: int = 10) -> list[str]:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    return ["".join(secrets.choice(alphabet) for _ in range(4)) + "-" + "".join(secrets.choice(alphabet) for _ in range(4))
            for _ in range(n)]


def backup_code_hash(code: str) -> str:
    return token_hash(re.sub(r"[^a-z0-9]", "", (code or "").lower()))


# ------------------------------------------------------------------ CAPTCHA (optional)

def captcha_ok(token: str | None, ip: str) -> bool:
    """Cloudflare Turnstile, when LEDGER_TURNSTILE_SECRET is set. Without it there is no CAPTCHA
    (sign-in is still protected by lockouts and the email-link fallback)."""
    secret = config.settings().turnstile_secret
    if not secret:
        return True
    if not token:
        return False
    import json
    import urllib.parse

    data = urllib.parse.urlencode({"secret": secret, "response": token, "remoteip": ip}).encode()
    try:
        with urllib.request.urlopen("https://challenges.cloudflare.com/turnstile/v0/siteverify", data, timeout=5) as r:
            return bool(json.loads(r.read()).get("success"))
    except Exception:
        log.warning("CAPTCHA verification unavailable")
        return False
