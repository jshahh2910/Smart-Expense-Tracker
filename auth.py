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
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import re
import secrets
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

def sign_up(email: str, name: str, password: str) -> int:
    email = check_email(email)
    name = db.clean_text(name, 60)
    if not name:
        raise AuthError("Enter your name.")
    if problem := password_problem(password, email, name):
        raise AuthError(problem)
    if db.get_user_by_email(email):
        raise AuthError("There's already an account for this email. Sign in instead.")
    return db.create_user(email, name, hash_password(password))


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
        if user and not user["password_hash"]:
            # Google-only account; saying so is more useful than a generic error, and the
            # address is only revealed after a wrong attempt was already counted.
            raise AuthError("This account uses Google. Choose Continue with Google instead.")
        raise AuthError("That email and password don't match. Check them and try again.")

    db.clear_failures(f"email:{email}")
    if needs_rehash(user["password_hash"]):
        db.set_password_hash(user["id"], hash_password(password))
    return user


def change_password(user: dict, current: str, new: str, keep_token: str | None) -> None:
    if user["password_hash"] and not verify_password(current, user["password_hash"]):
        raise AuthError("Your current password isn't right.")
    if problem := password_problem(new, user["email"], user["name"]):
        raise AuthError(problem)
    db.set_password_hash(user["id"], hash_password(new))
    # Anyone signed in elsewhere (perhaps with the old password) is signed out.
    db.delete_sessions(user["id"], keep=token_hash(keep_token) if keep_token else None)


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


def _client_ip() -> str | None:
    try:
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
    st.session_state.auth_mode = mode
    st.session_state.pop("auth_error", None)


def _submit_sign_in() -> None:
    s = st.session_state
    password = s.pop("si_password", "")
    try:
        user = authenticate(s.get("si_email", ""), password, _client_ip())
    except AuthError as e:
        s.auth_error = str(e)
        return
    s.pop("auth_error", None)
    _start(user["id"], bool(s.get("si_remember", True)))
    s.toast = f"Welcome back, {user['name'].split()[0]}"


def _submit_sign_up() -> None:
    s = st.session_state
    password = s.pop("su_password", "")
    try:
        uid = sign_up(s.get("su_email", ""), s.get("su_name", ""), password)
    except AuthError as e:
        s.auth_error = str(e)
        return
    s.pop("auth_error", None)
    _start(uid, True)
    s.toast = "Your account is ready"


def sign_in_page() -> None:
    import ui  # the design system; imported here to keep auth usable without it

    mode = st.session_state.get("auth_mode", "in")
    with st.container(key="auth_card"):
        st.markdown(
            '<div class="auth-head"><div class="brand auth-brand"><i></i></div>'
            f'<h1>{"Sign in to Ledger." if mode == "in" else "Create your account."}</h1>'
            f'<p>{"Your expenses, visible only to you." if mode == "in" else "One account keeps your expenses private to you."}</p></div>',
            unsafe_allow_html=True,
        )
        if err := st.session_state.get("auth_error"):
            st.markdown(f'<p class="auth-error" role="alert">{html.escape(err)}</p>', unsafe_allow_html=True)

        if mode == "in":
            with st.form("sign_in", border=False):
                st.text_input("Email", key="si_email", autocomplete="email", placeholder="name@example.com")
                st.text_input("Password", key="si_password", type="password", autocomplete="current-password")
                st.checkbox("Keep me signed in", value=True, key="si_remember")
                st.form_submit_button("Sign in", type="primary", use_container_width=True, on_click=_submit_sign_in)
        else:
            with st.form("sign_up", border=False):
                st.text_input("Name", key="su_name", autocomplete="name", max_chars=60)
                st.text_input("Email", key="su_email", autocomplete="email", placeholder="name@example.com")
                st.text_input("Password", key="su_password", type="password", autocomplete="new-password",
                              help=f"At least {MIN_PASSWORD} characters. A short phrase works well.")
                st.form_submit_button("Create account", type="primary", use_container_width=True, on_click=_submit_sign_up)

        if google_enabled():
            st.markdown('<div class="auth-or"><span>or</span></div>', unsafe_allow_html=True)
            if st.button("Continue with Google", key="google_login", icon=":material/account_circle:", use_container_width=True):
                st.login("google")

        with st.container(key="auth_switch", horizontal=True, horizontal_alignment="center", vertical_alignment="center", gap=None):
            if mode == "in":
                st.markdown('<span class="auth-switch-text">New to Ledger?</span>', unsafe_allow_html=True, width="content")
                st.button("Create an account", key="to_sign_up", type="tertiary", on_click=_set_mode, args=("up",))
            else:
                st.markdown('<span class="auth-switch-text">Already have an account?</span>', unsafe_allow_html=True, width="content")
                st.button("Sign in", key="to_sign_in", type="tertiary", on_click=_set_mode, args=("in",))
    ui.fx()


def require_user() -> dict:
    """Return the signed-in user, or show the sign-in page and stop this run."""
    user = current_user()
    st.session_state._user = user
    if user:
        st.session_state.pop("auth_signed_out", None)
        return user
    import ui
    ui.theme_name()
    ui.inject_css()
    cookie_sync()
    sign_in_page()
    st.stop()


def legacy_csv() -> Path | None:
    """The pre-accounts expenses.csv, offered only to the first account on this machine."""
    path = Path("expenses.csv")   # relative to where the app was started, as before accounts
    return path if path.exists() else None
