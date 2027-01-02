"""Accounts and sign-in for Ledger.

Two ways in:
  * Email and password, checked here. Passwords are hashed with scrypt
    (memory-hard, salted per user); the plain password is never stored.
  * Google, through Streamlit's built-in OpenID Connect support (st.login).
    It turns on when .streamlit/secrets.toml has an [auth.google] section.

After either one, the browser gets a random session token in a cookie. The
database stores only a SHA-256 of that token, so a copy of the database can't
be used to sign in. Signing out deletes the session on the server, which makes
the cookie useless even if someone copied it.

Repeated wrong passwords lock that email for 15 minutes (and a single address
that hammers many accounts gets locked too).

Signing up never says whether an email already has an account. The form always
answers "Check your email". A new address gets a link that makes the account
(nothing is made until it's opened); an address that has an account gets an
email saying so. Only whoever reads that inbox learns which.

Forgotten passwords: "Forgot password?" emails a one-time link (see mail.py). The
link carries a random token; the database keeps only its SHA-256, the link works
once, for 30 minutes, and only the newest one works. Asking for a link says the same
thing whether or not the account exists. Using it sets the new password, signs the
account out everywhere else, lifts any lockout and signs this browser in.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import ipaddress
import json
import os
import re
import secrets
import sqlite3
import time
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

import db

COOKIE = "ledger_session"
REMEMBER_TTL = 30 * 86400        # "Keep me signed in"
SHORT_TTL = 12 * 3600            # otherwise: until the browser closes, and at most 12 hours
LOCK_WINDOW = 15 * 60
MAX_FAILS_PER_EMAIL = 5
MAX_FAILS_PER_IP = 20
MIN_PASSWORD = 8
MAX_PASSWORD = 128
RESET_TTL = 30 * 60              # a reset link works for this long, once
MAX_RESETS_PER_EMAIL = 3         # per LOCK_WINDOW; more requests are quietly not sent
MAX_RESETS_PER_IP = 10           # per hour, across all emails
# Every sign-up sends an email, so these cap how many can be asked for, per hour: nobody gets to flood
# inboxes through Ledger. "In all" counts every sign-up wherever it comes from: on one computer, or
# behind a proxy, there's no address to go by. One inbox gets at most MAX_SIGNUP_EMAILS per LOCK_WINDOW;
# past that, more are quietly not sent (the form says the same thing either way).
SIGNUP_WINDOW = 3600
MAX_SIGNUPS_PER_IP = 10
MAX_SIGNUPS_IN_ALL = 30
MAX_SIGNUP_EMAILS = 3
CONFIRM_TTL = 24 * 3600          # a sign-up link works for this long, once
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{20,100}")

# scrypt cost: about 0.1 s per hash on a laptop, which makes guessing stolen hashes slow.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**15, 8, 1

COMMON_PASSWORDS = {
    "password", "password1", "password123", "12345678", "123456789", "1234567890", "qwerty123",
    "qwertyuiop", "iloveyou", "11111111", "00000000", "abc12345", "abcd1234", "letmein1",
    "welcome1", "admin123", "sunshine", "football", "baseball", "princess", "superman",
    "trustno1", "passw0rd", "p@ssw0rd", "monkey123", "dragon123", "india123", "qwerty12",
    "1q2w3e4r", "zaq12wsx", "asdfghjk", "87654321", "ledger123", "expenses",
}

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
WRONG_SIGN_IN = "Incorrect email or password."


class AuthError(ValueError):
    """A problem to show the person signing in, worded for them."""


# ---------------------------------------------------------------- passwords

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


_DUMMY_HASH: str | None = None


def _burn_time(password: str) -> None:
    """Do the same work as a real check, so response time doesn't reveal which emails have accounts."""
    global _DUMMY_HASH
    _DUMMY_HASH = _DUMMY_HASH or hash_password(secrets.token_hex(8))
    verify_password(password, _DUMMY_HASH)


# ---------------------------------------------------------------- validation

def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def check_email(email: str) -> str:
    email = normalize_email(email)
    if len(email) > 254 or not EMAIL_RE.match(email):
        raise AuthError("Enter a valid email address, like name@example.com.")
    return email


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
    return None


# ------------------------------------------------------------- core actions

def _sign_up_limit(ip: str | None) -> str | None:
    """Say so if there have been too many sign-ups lately; otherwise count this one."""
    keys = [("signup:any", MAX_SIGNUPS_IN_ALL)] + ([(f"signup:ip:{ip}", MAX_SIGNUPS_PER_IP)] if ip else [])
    for key, limit in keys:
        count, oldest = db.recent_failures(key, SIGNUP_WINDOW)
        if count >= limit:
            minutes = max(1, round(((oldest or time.time()) + SIGNUP_WINDOW - time.time()) / 60))
            return f"Too many sign-up attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}."
    db.record_failure(*(key for key, _ in keys))
    return None


def sign_up_problems(email: str, name: str, password: str) -> dict[str, str]:
    """Everything wrong with what was typed, at once, by field ("name", "email", "password"), so the
    form can show each message under its own field. Whether the email has an account is never one of
    them: see request_sign_up."""
    problems: dict[str, str] = {}
    name = db.clean_text(name, 60)
    if not name:
        problems["name"] = "Enter your name."
    try:
        email = check_email(email)
    except AuthError as e:
        problems["email"], email = str(e), ""
    if problem := password_problem(password, email, name):
        problems["password"] = problem
    return problems


def _sign_up_email_allowed(email: str) -> bool:
    """Count an email to this address; False once it has had enough lately."""
    key = f"signup:email:{email}"
    count, _ = db.recent_failures(key, LOCK_WINDOW)
    db.record_failure(key)
    return count < MAX_SIGNUP_EMAILS


def _send_confirmation(email: str, name: str, token: str) -> None:
    import mail
    mail.confirm_sign_up(email, name, f"{mail.app_url()}/?confirm={token}", CONFIRM_TTL // 3600)


def request_sign_up(email: str, name: str, password: str, ip: str | None = None) -> dict[str, str]:
    """The sign-up form. Returns problems by field (plus "form": too many sign-ups lately), or {} when
    the next step is "Check your email". What happens next is the same amount of work either way, and
    the answer is the same: a new address gets a link that makes the account, and an address that
    already has one gets an email saying so."""
    import mail

    if problems := sign_up_problems(email, name, password):
        return problems
    if msg := _sign_up_limit(ip):
        return {"form": msg}
    email, name = check_email(email), db.clean_text(name, 60)
    password_hash = hash_password(password)         # done either way, so both answers take as long
    allowed = _sign_up_email_allowed(email)
    if existing := db.get_user_by_email(email):
        if allowed:
            mail.account_exists(existing["email"], existing["name"], mail.app_url())
        return {}
    token = secrets.token_urlsafe(32)
    db.create_pending_signup(token_hash(token), email, name, password_hash, time.time() + CONFIRM_TTL)
    if allowed:
        _send_confirmation(email, name, token)
    return {}


def resend_sign_up(email: str) -> None:
    """ "Send it again" on the Check your email page: a fresh link for a sign-up still waiting, the
    "you already have an account" email again, or nothing if the sign-up has run out."""
    import mail

    email = normalize_email(email)
    if not EMAIL_RE.match(email) or not _sign_up_email_allowed(email):
        return
    if existing := db.get_user_by_email(email):
        mail.account_exists(existing["email"], existing["name"], mail.app_url())
        return
    token = secrets.token_urlsafe(32)
    if pending := db.renew_pending_signup(email, token_hash(token), time.time() + CONFIRM_TTL):
        _send_confirmation(email, pending["name"], token)


def confirm_sign_up(token: str | None) -> dict | str | None:
    """Open a sign-up link: make the account and return it. The link works once. Returns "exists" if
    the email got an account meanwhile (say, through Google), and None if the link doesn't work."""
    if not token or not TOKEN_RE.fullmatch(token):
        return None
    pending = db.take_pending_signup(token_hash(token))
    if not pending:
        return None
    try:
        uid = db.create_user(pending["email"], pending["name"], pending["password_hash"])
    except sqlite3.IntegrityError:
        return "exists"
    return db.get_user(uid)


def _create_account(email: str, name: str, password: str) -> int:
    try:
        return db.create_user(check_email(email), db.clean_text(name, 60), hash_password(password))
    except sqlite3.IntegrityError:      # the same email signed up a moment ago, in another tab
        raise AuthError("There's already an account for this email. Sign in instead.") from None


def sign_up(email: str, name: str, password: str) -> int:
    """Make an account at once, with no email step: for tests and scripts on this computer. The sign-up
    form uses request_sign_up, which never says whether an email is taken."""
    problems = sign_up_problems(email, name, password)
    for field in ("email", "name", "password"):        # one message, most basic first
        if field in problems:
            raise AuthError(problems[field])
    return _create_account(email, name, password)


def _lock_message(key: str, limit: int) -> str | None:
    count, oldest = db.recent_failures(key, LOCK_WINDOW)
    if count < limit:
        return None
    minutes = max(1, round((oldest + LOCK_WINDOW - time.time()) / 60))
    return f"Too many attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}."


def authenticate(email: str, password: str, ip: str | None = None) -> dict:
    """Return the user for these credentials, or raise AuthError. Wrong-password failures are counted."""
    email = normalize_email(email)
    keys = [f"email:{email}"] + ([f"ip:{ip}"] if ip else [])
    for key, limit in zip(keys, (MAX_FAILS_PER_EMAIL, MAX_FAILS_PER_IP)):
        if msg := _lock_message(key, limit):
            raise AuthError(msg)

    user = db.get_user_by_email(email) if email else None
    if user and user["password_hash"]:
        ok = verify_password(password, user["password_hash"])
    else:
        _burn_time(password)
        ok = False
    if not ok:
        db.record_failure(*keys)
        # The same words for a wrong password, an unknown email and a Google-only account, so a
        # failed sign-in never tells anyone which emails have accounts.
        raise AuthError(WRONG_SIGN_IN)

    db.clear_failures(f"email:{email}")
    if needs_rehash(user["password_hash"]):
        db.set_password_hash(user["id"], hash_password(password))
    return user


def check_own_password(user: dict, password: str) -> bool:
    """A signed-in person typing their password again, to change it or to delete the account. Wrong
    guesses count against the same limit as signing in, so a session left open on someone else's
    laptop can't be used to try password after password. Raises AuthError while locked."""
    key = f"email:{normalize_email(user['email'])}"
    if msg := _lock_message(key, MAX_FAILS_PER_EMAIL):
        raise AuthError(msg)
    if verify_password(password, user["password_hash"]):
        return True
    db.record_failure(key)
    return False


def change_password(user: dict, current: str, new: str, keep_token: str | None) -> None:
    if user["password_hash"] and not check_own_password(user, current):
        raise AuthError("Your current password isn't right.")
    if problem := password_problem(new, user["email"], user["name"]):
        raise AuthError(problem)
    db.set_password_hash(user["id"], hash_password(new))
    # Anyone signed in elsewhere (perhaps with the old password) is signed out.
    db.delete_sessions(user["id"], keep=token_hash(keep_token) if keep_token else None)


# ---------------------------------------------------------- forgotten passwords

def request_password_reset(email: str, ip: str | None = None) -> None:
    """Email a reset link if there is an account for this address. Says nothing either way."""
    import mail

    email = normalize_email(email)
    if not EMAIL_RE.match(email):
        raise AuthError("Enter the email you use for Ledger.")
    if ip:
        count, oldest = db.recent_failures(f"reset:ip:{ip}", 3600)
        if count >= MAX_RESETS_PER_IP:
            minutes = max(1, round((oldest + 3600 - time.time()) / 60))
            raise AuthError(f"Too many requests from here. Try again in {minutes} minute{'s' if minutes != 1 else ''}.")
    count, _ = db.recent_failures(f"reset:email:{email}", LOCK_WINDOW)
    db.record_failure(f"reset:email:{email}", *([f"reset:ip:{ip}"] if ip else []))
    if count >= MAX_RESETS_PER_EMAIL:
        return                       # enough emails are on their way; no more, and no hint about why
    user = db.get_user_by_email(email)
    if not user:
        return
    token = secrets.token_urlsafe(32)
    db.create_password_reset(user["id"], token_hash(token), time.time() + RESET_TTL)
    mail.password_reset(user["email"], user["name"], f"{mail.app_url()}/?reset={token}", RESET_TTL // 60)


def reset_link_user(token: str | None) -> dict | None:
    """The account a reset link is for, while the link still works."""
    if not token or not TOKEN_RE.fullmatch(token):
        return None
    uid = db.password_reset_user(token_hash(token))
    return db.get_user(uid) if uid else None


def reset_password(token: str, new: str) -> dict:
    """Set a new password through a reset link. Returns the user; the link can't be used again."""
    user = reset_link_user(token)
    if not user:
        raise AuthError("This link has expired or was already used. Ask for a new one.")
    if problem := password_problem(new, user["email"], user["name"]):
        raise AuthError(problem)          # the link still works, so they can try another password
    if db.use_password_reset(token_hash(token)) != user["id"]:
        raise AuthError("This link has expired or was already used. Ask for a new one.")
    db.set_password_hash(user["id"], hash_password(new))
    db.delete_sessions(user["id"])                 # whoever knew the old password is signed out
    db.clear_failures(f"email:{normalize_email(user['email'])}")  # and a lockout from the forgotten one is lifted
    return db.get_user(user["id"])


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_session(user_id: int, remember: bool = True) -> str:
    token = secrets.token_urlsafe(32)
    db.create_session(token_hash(token), user_id, REMEMBER_TTL if remember else SHORT_TTL)
    return token


# ------------------------------------------------------- Streamlit session

def google_enabled() -> bool:
    try:
        return bool(st.secrets.load_if_toml_exists() and "google" in st.secrets.get("auth", {}))
    except Exception:
        return False


def forwarded_ip(header: str | None) -> str | None:
    """The address our own reverse proxy saw, from X-Forwarded-For: the last entry, because the
    proxy appends the real peer after anything the visitor sent. None if it isn't an address."""
    hops = [h.strip() for h in (header or "").split(",") if h.strip()]
    try:
        return str(ipaddress.ip_address(hops[-1])) if hops else None
    except ValueError:
        return None


def _client_ip() -> str | None:
    """Who to count sign-in, sign-up and reset attempts against. Behind a reverse proxy every
    connection comes from the proxy, so the per-address limits would either lump everyone together or
    (proxy on this machine) not apply at all. Set LEDGER_TRUSTED_PROXY=1 only when a proxy is in
    front: without one, a visitor could write the header themselves and dodge the limit."""
    try:
        if os.environ.get("LEDGER_TRUSTED_PROXY", "").strip().lower() in ("1", "true", "yes"):
            if ip := forwarded_ip(st.context.headers.get("X-Forwarded-For")):
                return ip
        return st.context.ip_address
    except Exception:
        return None


def _cookie_token() -> str | None:
    try:
        value = st.context.cookies.get(COOKIE)
    except Exception:
        return None
    # Only a token we could have issued: URL-safe base64, sensible length.
    if isinstance(value, str) and 20 <= len(value) <= 100 and re.fullmatch(r"[A-Za-z0-9_-]+", value):
        return value
    return None


def _start(user_id: int, remember: bool) -> None:
    old = st.session_state.get("auth_token")
    if old:
        db.delete_session(token_hash(old))
    st.session_state.auth_token = issue_session(user_id, remember)
    st.session_state.auth_remember = remember


def _google_user() -> dict | None:
    """Map a Google sign-in onto a Ledger account, creating or linking one when needed."""
    if not google_enabled() or not st.user.is_logged_in:
        return None
    sub, email = str(st.user.get("sub", "")), normalize_email(st.user.get("email", ""))
    if not sub or not email:
        return None
    user = db.get_user_by_google(sub)
    if not user:
        existing = db.get_user_by_email(email)
        if existing and st.user.get("email_verified"):
            db.link_google(existing["id"], sub)     # Google has proved they own this address
            user = db.get_user(existing["id"])
        elif existing:
            st.session_state.auth_error = "There's already an account for this email. Sign in with your password."
            st.logout()
            return None
        elif not st.user.get("email_verified"):
            # An account made for an address nobody has proved is theirs could be claimed by its real
            # owner later (through "Forgot password?") while this Google login still opened it.
            st.session_state.auth_error = "Google hasn't confirmed this email address. Confirm it with Google, or sign up with a password."
            st.logout()
            return None
        else:
            name = db.clean_text(st.user.get("name") or email.split("@")[0], 60)
            user = db.get_user(db.create_user(email, name, google_sub=sub))
    _start(user["id"], remember=True)
    return user


def current_user() -> dict | None:
    """The signed-in user for this browser, or None."""
    token = st.session_state.get("auth_token") or _cookie_token()
    if token:
        uid = db.session_user(token_hash(token))
        user = db.get_user(uid) if uid else None
        if user:
            st.session_state.auth_token = token
            return user
        st.session_state.pop("auth_token", None)
    return _google_user()


def sign_out(everywhere: bool = False) -> None:
    token = st.session_state.pop("auth_token", None)
    user = current_user_cached()
    if token:
        db.delete_session(token_hash(token))
    if everywhere and user:
        db.delete_sessions(user["id"])
    theme = st.session_state.get("theme")
    st.session_state.clear()
    st.session_state.auth_signed_out = True
    if theme:
        st.session_state.theme = theme
    if google_enabled() and st.user.is_logged_in:
        st.logout()


def current_user_cached() -> dict | None:
    return st.session_state.get("_user")


def cookie_sync() -> None:
    """Keep the browser's session cookie in step with this session (set, refresh or clear)."""
    token = st.session_state.get("auth_token")
    secure = "; Secure" if str(getattr(st.context, "url", "") or "").startswith("https") else ""
    if token:
        age = f"; Max-Age={REMEMBER_TTL}" if st.session_state.get("auth_remember", True) else ""
        cookie = f"{COOKIE}={token}; Path=/; SameSite=Strict{age}{secure}"
    elif _cookie_token() or st.session_state.get("auth_signed_out"):
        cookie = f"{COOKIE}=; Path=/; Max-Age=0; SameSite=Strict{secure}"
    else:
        return
    with st.container(key="cookiehost"):
        components.html(f"<script>parent.document.cookie = {json.dumps(cookie)};</script>", height=0)


# ------------------------------------------------------------ sign-in page

def _set_mode(mode: str) -> None:
    s = st.session_state
    s.auth_mode = mode
    for key in ("auth_error", "auth_failed", "fp_resent", "su_errors", "su_resent"):
        s.pop(key, None)
    if mode == "forgot" and not s.get("fp_email"):
        s.fp_email = s.get("si_email", "")


def _submit_sign_in() -> None:
    s = st.session_state
    # Set to empty rather than removed: only a value set here makes the browser empty the field too,
    # so a wrong password doesn't sit there after the error.
    password, s.si_password = s.get("si_password", ""), ""
    try:
        user = authenticate(s.get("si_email", ""), password, _client_ip())
    except AuthError as e:
        s.auth_error = str(e)
        s.auth_failed = True        # brings up the "Forgot your password?" card
        return
    s.pop("auth_error", None)
    s.pop("auth_failed", None)
    _start(user["id"], bool(s.get("si_remember", False)))
    import ui  # here, not at the top: ui imports auth

    first = (user["name"] or "").split()
    s.toast = f"Welcome back, {ui.plain(first[0])}" if first else "Welcome back"


def _forgot_from_sign_in() -> None:
    """"Forgot password?" sits inside the sign-in form, so pressing it submits what was typed.
    The email carries over to the reset form; the password is dropped, never kept."""
    st.session_state.pop("si_password", None)
    _set_mode("forgot")


def _submit_sign_up() -> None:
    s = st.session_state
    password = s.pop("su_password", "")
    s.pop("auth_error", None)
    if problems := request_sign_up(s.get("su_email", ""), s.get("su_name", ""), password, _client_ip()):
        if "form" in problems:
            s.auth_error = problems.pop("form")
        s.su_errors = problems           # each shown under its own field
        return
    s.pop("su_errors", None)
    s.su_sent_to = normalize_email(s.get("su_email", ""))
    s.auth_mode = "up_sent"


def _resend_sign_up() -> None:
    s = st.session_state
    resend_sign_up(s.get("su_sent_to", ""))
    s.su_resent = True


def _open_sign_up_link(token: str) -> None:
    """Where a sign-up link lands. Signs the new account in, or says why the link didn't work."""
    s = st.session_state
    result = confirm_sign_up(token)
    del st.query_params["confirm"]          # the spent token leaves the address bar
    if isinstance(result, dict):
        # Signed in until the browser closes, as on the sign-in form with its box unticked: nobody asked
        # to stay signed in on what may be a shared device. Staying signed in is a choice made at sign-in.
        _start(result["id"], False)
        s.toast = "Your account is ready"
    else:
        s.auth_mode = "link_used" if result == "exists" else "link_expired"


def _submit_forgot() -> None:
    s = st.session_state
    email = s.get("fp_email", "")
    try:
        request_password_reset(email, _client_ip())
    except AuthError as e:
        s.auth_error = str(e)
        return
    s.pop("auth_error", None)
    s.fp_sent_to = normalize_email(email)
    s.auth_mode = "sent"


def _resend() -> None:
    s = st.session_state
    s.fp_email = s.get("fp_sent_to", "")
    _submit_forgot()
    s.fp_resent = True


def _leave_reset(mode: str) -> None:
    if "reset" in st.query_params:
        del st.query_params["reset"]
    _set_mode(mode)


def _submit_reset(token: str) -> None:
    s = st.session_state
    new, again = s.pop("rp_password", ""), s.pop("rp_confirm", "")
    if new != again:
        s.auth_error = "Those two passwords don't match. Type the same one twice."
        return
    try:
        user = reset_password(token, new)
    except AuthError as e:
        s.auth_error = str(e)
        return
    for key in ("auth_error", "auth_failed", "fp_resent"):
        s.pop(key, None)
    s.auth_mode = "in"
    if "reset" in st.query_params:
        del st.query_params["reset"]     # the spent token leaves the address bar
    _start(user["id"], False)            # until the browser closes, like sign-up (see _submit_sign_up)
    s.toast = "Password changed. You're signed in."


def _head(title: str, sub: str, mark: str | None = None, tone: str = "") -> None:
    """The top of the card: Ledger's mark (or an icon in a circle), a headline and one line."""
    import ui

    top = (f'<div class="auth-mark {tone}" aria-hidden="true">{ui.icon(mark, 30, 1.6)}</div>' if mark
           else f'<div class="brand auth-brand">{ui.brand_mark(48)}</div>')
    st.markdown(f'<div class="auth-head">{top}<h1>{title}</h1><p>{sub}</p></div>', unsafe_allow_html=True)


def _field_note(text: str | None, bad: bool = True) -> None:
    """A line under a sign-up field: its problem in red, or (bad=False) a quiet rule."""
    if text:
        role = ' role="alert"' if bad else ""
        st.markdown(f'<p class="auth-field-note{" bad" if bad else ""}"{role}>{html.escape(text)}</p>',
                    unsafe_allow_html=True)


def _error() -> None:
    if err := st.session_state.get("auth_error"):
        st.markdown(f'<p class="auth-error" role="alert">{html.escape(err)}</p>', unsafe_allow_html=True)


def _switch(text: str, label: str, key: str, on_click, args: tuple) -> None:
    with st.container(key="auth_switch", horizontal=True, horizontal_alignment="center", vertical_alignment="center", gap=None):
        st.markdown(f'<span class="auth-switch-text">{text}</span>', unsafe_allow_html=True, width="content")
        st.button(label, key=key, type="tertiary", on_click=on_click, args=args)


def sign_in_page() -> None:
    import mail
    import ui  # the design system; imported here to keep auth usable without it

    s = st.session_state
    mode = s.get("auth_mode", "in")
    with st.container(key="auth_card"):
        if mode == "in":
            _head("Sign in to Ledger", "Your spending, in one place.")
            _error()
            # The fields and buttons come in the order they're seen, so Tab goes Email, Password, Forgot
            # password?, Keep me signed in, Sign in. Enter doesn't submit on its own here (a form's Enter
            # presses its first button, which would be Forgot password?): the page script presses Sign in.
            with st.form("sign_in", border=False, enter_to_submit=False):
                st.text_input("Email", key="si_email", autocomplete="username", placeholder="name@example.com")
                with st.container(key="si_pw", gap=None):
                    st.text_input("Password", key="si_password", type="password", autocomplete="current-password")
                    # Drawn at the right end of the Password label's line.
                    st.form_submit_button("Forgot password?", key="to_forgot", type="tertiary", on_click=_forgot_from_sign_in)
                st.checkbox("Keep me signed in", value=False, key="si_remember")   # off: devices get shared
                st.form_submit_button("Sign in", type="primary", width="stretch", on_click=_submit_sign_in)
            if s.get("auth_failed"):
                with st.container(key="auth_help"):
                    st.markdown(
                        f'<div class="auth-help"><span class="auth-help-icon" aria-hidden="true">{ui.icon("key", 20, 1.8)}</span>'
                        '<div><b>Forgot your password?</b><span>We\'ll email you a link to choose a new one. '
                        'Your expenses stay exactly as they are. Just signed up? Open the link we emailed you first.'
                        '</span></div></div>',
                        unsafe_allow_html=True,
                    )
                    st.button("Email me a reset link", key="forgot_cta", width="stretch", on_click=_set_mode, args=("forgot",))

        elif mode == "up":
            _head("Create your account", "Track where your money goes.")
            _error()
            errs = s.get("su_errors") or {}
            with st.form("sign_up", border=False):
                st.text_input("Name", key="su_name", autocomplete="name", max_chars=60)
                _field_note(errs.get("name"))
                st.text_input("Email", key="su_email", autocomplete="username", placeholder="name@example.com")
                _field_note(errs.get("email"))
                st.text_input("Password", key="su_password", type="password", autocomplete="new-password")
                # The rule is in sight before you type, not behind a "?"; a problem replaces it in red.
                _field_note(errs.get("password") or f"At least {MIN_PASSWORD} characters. A short phrase works well.",
                            bad=bool(errs.get("password")))
                st.form_submit_button("Create account", type="primary", width="stretch", on_click=_submit_sign_up)

        elif mode == "forgot":
            _head("Reset your password", "Enter the email you use for Ledger and we'll send you a link to choose a new password.", "key")
            _error()
            with st.form("forgot", border=False):
                st.text_input("Email", key="fp_email", autocomplete="email", placeholder="name@example.com")
                st.form_submit_button("Send reset link", type="primary", width="stretch", on_click=_submit_forgot)

        elif mode == "up_sent":
            # Word for word the same whether or not the email already has an account.
            to = html.escape(s.get("su_sent_to", ""))
            _head("Check your email", f"We've sent an email to <b>{to}</b>. Open the link in it to finish signing up.", "mail")
            _error()
            st.markdown(
                f'<p class="auth-fine">The link works once, for {CONFIRM_TTL // 3600} hours. '
                'Nothing after a minute? Look in your spam folder.</p>', unsafe_allow_html=True)
            _outbox_note(mail)
            st.button("Back to sign in", key="up_sent_back", width="stretch", on_click=_set_mode, args=("in",))

        elif mode == "link_expired":
            _head("This link has expired",
                  f"Sign-up links work once, for {CONFIRM_TTL // 3600} hours, and only the newest one works. "
                  "Sign up again to get a new link.", "clock", "quiet")
            st.button("Sign up again", key="link_again", type="primary", width="stretch", on_click=_set_mode, args=("up",))

        elif mode == "link_used":
            # Only someone who can read this inbox gets here, so saying so gives nothing away.
            _head("You already have an account", "This email has a Ledger account, so no new one was made. "
                  "Sign in with it, or reset its password if you've forgotten it.", "key", "quiet")
            st.button("Sign in", key="link_sign_in", type="primary", width="stretch", on_click=_set_mode, args=("in",))

        else:  # "sent"
            to = html.escape(s.get("fp_sent_to", ""))
            _head("Check your email", f"If there's a Ledger account for <b>{to}</b>, a link to reset its password is on its way.", "mail")
            _error()
            st.markdown(
                f'<p class="auth-fine">The link works once, for {RESET_TTL // 60} minutes. '
                'Nothing after a minute? Look in your spam folder.</p>', unsafe_allow_html=True)
            _outbox_note(mail)
            st.button("Back to sign in", key="sent_back", width="stretch", on_click=_set_mode, args=("in",))

        if mode in ("in", "up") and google_enabled():
            st.markdown('<div class="auth-or"><span>or</span></div>', unsafe_allow_html=True)
            if st.button("Continue with Google", key="google_login", icon=":material/account_circle:", width="stretch"):
                st.login("google")

        if mode == "in":
            _switch("New to Ledger?", "Create an account", "to_sign_up", _set_mode, ("up",))
        elif mode == "up":
            _switch("Already have an account?", "Sign in", "to_sign_in", _set_mode, ("in",))
        elif mode == "forgot":
            _switch("Remembered it?", "Back to sign in", "forgot_back", _set_mode, ("in",))
        elif mode == "up_sent":
            if s.get("su_resent"):
                st.markdown('<p class="auth-fine center">Sent again. Use the newest email.</p>', unsafe_allow_html=True)
            else:
                _switch("Didn't get it?", "Send it again", "up_resend", _resend_sign_up, ())
        elif mode == "sent":
            if s.get("fp_resent"):
                st.markdown('<p class="auth-fine center">Sent again. Use the newest email.</p>', unsafe_allow_html=True)
            else:
                _switch("Didn't get it?", "Send it again", "resend", _resend, ())
    st.markdown('<p class="auth-legal"><a href="?privacy" target="_self">Privacy</a></p>', unsafe_allow_html=True)
    ui.fx()


def privacy_page() -> None:
    """The privacy policy for someone who isn't signed in: the sign-in page links here as ?privacy."""
    import ui

    with st.container(key="privacy_public"):
        st.markdown(f'<div class="brand">{ui.brand_mark(20)}<span>Ledger</span></div>', unsafe_allow_html=True)
        ui.privacy_doc(with_title=True)
        st.markdown('<p class="privacy-back"><a href="./" target="_self">Back to Ledger</a></p>', unsafe_allow_html=True)
    ui.fx()


def _outbox_note(mail) -> None:
    if not mail.configured():
        st.markdown(
            '<p class="auth-note">Email isn\'t set up on this computer yet, so Ledger saves these messages in '
            '<b>data/outbox</b> instead of sending them. Open the newest file there to find the link.</p>',
            unsafe_allow_html=True)


def reset_page(token: str) -> None:
    """Where the emailed link lands: choose a new password, or ask for a fresh link if it has run out."""
    import ui

    user = reset_link_user(token)
    with st.container(key="auth_card"):
        if not user and current_user():
            _head("This link has expired", "You're already signed in, so you don't need it. Your password can be "
                  "changed from your account menu.", "clock", "quiet")
            st.button("Open Ledger", key="reset_open", type="primary", width="stretch", on_click=_leave_reset, args=("in",))
        elif not user:
            _head("This link has expired",
                  f"Reset links work once, for {RESET_TTL // 60} minutes, and only the newest one works. "
                  "Ask for a new link and open it soon after.", "clock", "quiet")
            st.button("Send a new link", key="reset_new", type="primary", width="stretch", on_click=_leave_reset, args=("forgot",))
            _switch("Remembered it?", "Back to sign in", "reset_back", _leave_reset, ("in",))
        else:
            _head("Choose a new password",
                  f"For <b>{html.escape(user['email'])}</b>. You'll be signed in here and signed out everywhere else.", "key")
            _error()
            with st.form("reset", border=False):
                st.text_input("New password", key="rp_password", type="password", autocomplete="new-password")
                # The rule in sight, as on sign-up, rather than behind a "?" that touch screens can't hover.
                _field_note(f"At least {MIN_PASSWORD} characters. A short phrase works well.", bad=False)
                st.text_input("Type it again", key="rp_confirm", type="password", autocomplete="new-password")
                st.form_submit_button("Save new password", type="primary", width="stretch", on_click=_submit_reset, args=(token,))
    ui.fx()


def _auth_screen(render, *args, sync_cookie: bool = True) -> None:
    import ui

    st.session_state._user = None
    ui.theme_name()
    ui.inject_css()
    render(*args)
    if sync_cookie:
        cookie_sync()       # after the card: an invisible helper above it would push it down, then let go
    st.stop()


def require_user() -> dict:
    """Return the signed-in user, or show the sign-in page (or a password-reset page) and stop this run."""
    if "privacy" in st.query_params:
        # Readable before signing up, and without touching any session.
        _auth_screen(privacy_page, sync_cookie=False)
    token = st.query_params.get("reset")
    if token is not None:
        # Leave the session cookie alone here: opening an old link mustn't sign anyone out.
        _auth_screen(reset_page, token, sync_cookie=False)
    if (token := st.query_params.get("confirm")) is not None:
        _open_sign_up_link(token)
    user = current_user()
    st.session_state._user = user
    if user:
        st.session_state.pop("auth_signed_out", None)
        return user
    _auth_screen(sign_in_page)


def legacy_csv() -> Path | None:
    """The pre-accounts expenses.csv, offered only to the first account on this machine."""
    path = Path("expenses.csv")   # relative to where the app was started, as before accounts
    return path if path.exists() else None
