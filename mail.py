"""Email for Ledger: password-reset links, and the link that confirms a new account's email.

Sent through SMTP when a mail server is set up, otherwise saved as an .eml file in an
outbox folder next to the database (data/outbox), so the flow works on a laptop with no
mail server: open the file in Mail to find the link.

Settings, from .streamlit/secrets.toml or environment variables (the same names the API
server uses). Environment variables win.

    [smtp]                         LEDGER_SMTP_HOST, LEDGER_SMTP_PORT, LEDGER_SMTP_USER,
    host = "smtp.gmail.com"        LEDGER_SMTP_PASSWORD, LEDGER_SMTP_FROM,
    port = 587                     LEDGER_SMTP_STARTTLS
    user = "you@gmail.com"
    password = "app password"      Links in emails point at [app] url / LEDGER_STREAMLIT_URL
    from = "Ledger <you@gmail.com>"  (default http://localhost:8501). It is configured, never
                                   taken from the request, so a forged Host header can't
                                   redirect someone's reset link to another site.

Everything a person typed is escaped before it goes into an email. Nothing here logs a
link or a password.
"""

from __future__ import annotations

import html
import logging
import os
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

import db

log = logging.getLogger("ledger.mail")

BACKGROUND = True        # send over SMTP in a thread, so a request takes as long whether or not the account exists


SECRETS = Path(__file__).resolve().parent / ".streamlit" / "secrets.toml"


def _secrets_section(name: str) -> dict:
    """A section of .streamlit/secrets.toml, read fresh each time so new settings apply without a restart."""
    try:
        import tomllib

        with open(SECRETS, "rb") as f:
            return dict(tomllib.load(f).get(name, {}))
    except (OSError, ValueError):
        return {}


def _setting(section: dict, key: str, env: str, default: str = "") -> str:
    value = os.environ.get(env)
    if value is not None:
        return value
    return str(section.get(key, default))


def settings() -> dict:
    smtp, app = _secrets_section("smtp"), _secrets_section("app")
    user = _setting(smtp, "user", "LEDGER_SMTP_USER")
    return {
        "host": _setting(smtp, "host", "LEDGER_SMTP_HOST"),
        "port": int(_setting(smtp, "port", "LEDGER_SMTP_PORT", "587") or 587),
        "user": user,
        "password": _setting(smtp, "password", "LEDGER_SMTP_PASSWORD"),
        # Gmail and most providers only send "from" the account that signed in.
        "from": _setting(smtp, "from", "LEDGER_SMTP_FROM", f"Ledger <{user}>" if user else "Ledger <no-reply@localhost>"),
        "starttls": _setting(smtp, "starttls", "LEDGER_SMTP_STARTTLS", "true").strip().lower() not in ("0", "false", "no"),
        "app_url": _setting(app, "url", "LEDGER_STREAMLIT_URL", "http://localhost:8501").rstrip("/"),
    }


def configured() -> bool:
    """Is a mail server set up? Without one, emails go to the outbox folder."""
    return bool(settings()["host"])


def outbox() -> Path:
    return db.db_path().parent / "outbox"


def app_url() -> str:
    return settings()["app_url"]


def deliver(msg: EmailMessage, s: dict) -> None:
    """Hand one message to the mail server. Raises if it can't be sent."""
    context = ssl.create_default_context()
    if s["port"] == 465:
        server = smtplib.SMTP_SSL(s["host"], s["port"], timeout=20, context=context)
    else:
        server = smtplib.SMTP(s["host"], s["port"], timeout=20)
    with server:
        if s["port"] != 465 and s["starttls"]:
            server.starttls(context=context)
        if s["user"]:
            server.login(s["user"], s["password"])
        server.send_message(msg)


def _deliver(msg: EmailMessage, s: dict) -> None:
    try:
        deliver(msg, s)
        log.info("email sent: %s", msg["Subject"])
    except Exception as e:     # never surfaces to the visitor: that would say whether the account exists
        log.error("email not sent (%s), saved to the outbox instead: %s", type(e).__name__, msg["Subject"])
        _save(msg)


def send(to: str, subject: str, text: str, body_html: str) -> None:
    s = settings()
    msg = EmailMessage()
    msg["From"] = s["from"]
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain="ledger.local")
    msg.set_content(text)
    msg.add_alternative(body_html, subtype="html")
    if s["host"]:
        if BACKGROUND:
            threading.Thread(target=_deliver, args=(msg, s), daemon=True).start()
        else:
            _deliver(msg, s)
        return
    _save(msg)
    log.info("no mail server set up; email saved to the outbox")


def _save(msg: EmailMessage) -> None:
    box = outbox()
    box.mkdir(parents=True, exist_ok=True)
    path = box / f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**9:09d}.eml"
    path.write_bytes(bytes(msg))
    try:
        os.chmod(path, 0o600)      # the link in it is as good as a password for 30 minutes
    except OSError:
        pass


# ------------------------------------------------------------------ the email

RESET_FOOTER = ("You're getting this because someone asked to reset the password for this email on Ledger. "
                "If it wasn't you, ignore this email: your password stays the same.")


def _page(title: str, body: str, footer: str = RESET_FOOTER) -> str:
    font = "-apple-system,BlinkMacSystemFont,'SF Pro Text','Segoe UI',Roboto,Helvetica,Arial,sans-serif"
    return f"""<!doctype html><html><body style="margin:0;padding:0;background:#f5f5f7;font-family:{font};color:#1d1d1f">
<div style="max-width:520px;margin:0 auto;padding:40px 24px">
<div style="font-size:17px;font-weight:600;letter-spacing:-.02em;margin-bottom:24px">Ledger</div>
<div style="background:#ffffff;border-radius:22px;padding:36px 32px">
<h1 style="font-size:28px;line-height:1.15;margin:0 0 14px;font-weight:600;letter-spacing:-.01em">{html.escape(title)}</h1>
{body}
</div>
<p style="font-size:12px;color:#6e6e73;margin:22px 4px 0;line-height:1.5">{html.escape(footer)}</p>
</div></body></html>"""


def password_reset(to: str, name: str, url: str, minutes: int) -> None:
    first = (name or "").split()[0] if (name or "").split() else "there"
    safe_url = html.escape(url, quote=True)
    p = 'style="font-size:17px;line-height:1.47;margin:0 0 12px;color:#1d1d1f"'
    body = (
        f'<p {p}>Hi {html.escape(first)}, tap the button to choose a new password for your Ledger account.</p>'
        f'<p style="margin:28px 0"><a href="{safe_url}" style="background:#0071e3;color:#ffffff;text-decoration:none;'
        f'padding:13px 24px;border-radius:980px;font-size:17px;display:inline-block">Choose a new password</a></p>'
        f'<p style="font-size:14px;line-height:1.5;color:#6e6e73;margin:0 0 6px">The link works once, for {minutes} minutes. '
        'If you asked more than once, use the newest email.</p>'
        f'<p style="font-size:13px;line-height:1.5;color:#6e6e73;margin:18px 0 0">Button not working? Copy this link into your browser:<br>'
        f'<a href="{safe_url}" style="color:#0066cc;word-break:break-all">{safe_url}</a></p>'
    )
    text = (
        f"Hi {first},\n\nChoose a new password for your Ledger account here:\n{url}\n\n"
        f"The link works once, for {minutes} minutes. If you asked more than once, use the newest email.\n\n"
        "If it wasn't you, ignore this email: your password stays the same."
    )
    send(to, "Reset your Ledger password", text, _page("Reset your password", body))


_P = 'style="font-size:17px;line-height:1.47;margin:0 0 12px;color:#1d1d1f"'


def _first_name(name: str) -> str:
    return (name or "").split()[0] if (name or "").split() else "there"


def _button(url: str, label: str) -> str:
    safe_url = html.escape(url, quote=True)
    return (f'<p style="margin:28px 0"><a href="{safe_url}" style="background:#0071e3;color:#ffffff;text-decoration:none;'
            f'padding:13px 24px;border-radius:980px;font-size:17px;display:inline-block">{html.escape(label)}</a></p>')


def _fallback(url: str) -> str:
    safe_url = html.escape(url, quote=True)
    return ('<p style="font-size:13px;line-height:1.5;color:#6e6e73;margin:18px 0 0">Button not working? Copy this link into your browser:<br>'
            f'<a href="{safe_url}" style="color:#0066cc;word-break:break-all">{safe_url}</a></p>')


def confirm_sign_up(to: str, name: str, url: str, hours: int) -> None:
    """The link that finishes a sign-up. Until it is opened there is no account."""
    first = _first_name(name)
    footer = ("You're getting this because someone used this email to sign up for Ledger. "
              "If it wasn't you, ignore this email: no account is made unless the link is opened.")
    body = (
        f'<p {_P}>Hi {html.escape(first)}, tap the button to confirm this is your email. Your Ledger account '
        'is made then, and you\'re signed in.</p>'
        + _button(url, "Confirm and sign in")
        + f'<p style="font-size:14px;line-height:1.5;color:#6e6e73;margin:0 0 6px">The link works once, for {hours} hours. '
        'If you signed up more than once, use the newest email.</p>'
        + _fallback(url)
    )
    text = (
        f"Hi {first},\n\nConfirm this is your email, and your Ledger account is made:\n{url}\n\n"
        f"The link works once, for {hours} hours. If you signed up more than once, use the newest email.\n\n{footer}"
    )
    send(to, "Confirm your email for Ledger", text, _page("Confirm your email", body, footer))


def account_exists(to: str, name: str, sign_in_url: str) -> None:
    """Someone signed up with an email that already has an account. Only its owner learns that."""
    first = _first_name(name)
    footer = ("You're getting this because someone tried to sign up for Ledger with this email. "
              "If it wasn't you, ignore this email: nothing about your account has changed.")
    body = (
        f'<p {_P}>Hi {html.escape(first)}, someone, probably you, tried to make a new Ledger account with this email. '
        'You already have one, so no new account was made.</p>'
        + _button(sign_in_url, "Sign in")
        + '<p style="font-size:14px;line-height:1.5;color:#6e6e73;margin:0 0 6px">Forgotten your password? '
        'Choose \u201cForgot password?\u201d on the sign-in page and we\'ll email you a link to choose a new one.</p>'
        + _fallback(sign_in_url)
    )
    text = (
        f"Hi {first},\n\nSomeone, probably you, tried to make a new Ledger account with this email. "
        f"You already have one, so no new account was made. Sign in here:\n{sign_in_url}\n\n"
        "Forgotten your password? Choose \u201cForgot password?\u201d on the sign-in page.\n\n" + footer
    )
    send(to, "You already have a Ledger account", text, _page("You already have an account", body, footer))
