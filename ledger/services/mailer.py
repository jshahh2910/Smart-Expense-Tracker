"""Email: sent through SMTP when it's configured, otherwise written to the outbox folder.

Development needs no mail server: every email lands in data/outbox as an .eml file (and the link
in it is logged), so sign-up, password reset and sign-in links all work locally.
Everything a person typed is escaped before it goes into an email.
"""

from __future__ import annotations

import html
import logging
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from ledger import config

log = logging.getLogger("ledger.mail")


def _wrap(title: str, body_html: str) -> str:
    return f"""<!doctype html><html><body style="margin:0;background:#f5f5f7;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#1d1d1f">
<div style="max-width:520px;margin:0 auto;padding:40px 24px">
<div style="font-size:15px;font-weight:600;margin-bottom:28px">Ledger</div>
<div style="background:#fff;border-radius:20px;padding:32px 28px">
<h1 style="font-size:24px;line-height:1.2;margin:0 0 14px;font-weight:600">{html.escape(title)}</h1>
{body_html}
</div>
<p style="font-size:12px;color:#86868b;margin-top:22px;line-height:1.5">You're getting this because of an action on your Ledger account. If it wasn't you, you can ignore it.</p>
</div></body></html>"""


def _button(url: str, label: str) -> str:
    return (f'<p style="margin:24px 0"><a href="{html.escape(url)}" style="background:#0071e3;color:#fff;'
            f'text-decoration:none;padding:12px 22px;border-radius:999px;font-weight:600;display:inline-block">'
            f'{html.escape(label)}</a></p><p style="font-size:13px;color:#6e6e73;line-height:1.5">Or open this link: '
            f'<br><a href="{html.escape(url)}" style="color:#0066cc;word-break:break-all">{html.escape(url)}</a></p>')


def _p(text: str) -> str:
    return f'<p style="font-size:16px;line-height:1.5;margin:0 0 12px">{text}</p>'


def send(to: str, subject: str, text: str, body_html: str | None = None) -> None:
    s = config.settings()
    msg = EmailMessage()
    msg["From"] = s.smtp_from
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain="ledger.local")
    msg.set_content(text)
    if body_html:
        msg.add_alternative(body_html, subtype="html")
    if s.resend_api_key:
        import httpx

        from_ = s.smtp_from
        r = httpx.post("https://api.resend.com/emails", timeout=15,
                       headers={"Authorization": f"Bearer {s.resend_api_key}"},
                       json={"from": from_, "to": [to], "subject": subject, "text": text,
                             **({"html": body_html} if body_html else {})})
        r.raise_for_status()
        log.info("email sent", extra={"kind": subject, "via": "resend"})
        return
    if s.smtp_configured:
        context = ssl.create_default_context()
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
            if s.smtp_starttls:
                smtp.starttls(context=context)
            if s.smtp_user:
                smtp.login(s.smtp_user, s.smtp_password)
            smtp.send_message(msg)
        log.info("email sent", extra={"kind": subject})
        return
    s.outbox_dir.mkdir(parents=True, exist_ok=True)
    path = s.outbox_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**9:09d}.eml"
    path.write_bytes(bytes(msg))
    log.info("email written to outbox (no SMTP server configured): %s", path.name)


def link(path: str, token: str) -> str:
    return f"{config.settings().app_url}/{path}?token={token}"


# ------------------------------------------------------------------ the emails Ledger sends

def verify_email(to: str, name: str, token: str) -> None:
    url = link("verify", token)
    send(to, "Confirm your email for Ledger",
         f"Hi {name},\n\nConfirm your email to finish creating your Ledger account:\n{url}\n\n"
         "The link works for 24 hours.",
         _wrap("Confirm your email", _p(f"Hi {html.escape(name)}, confirm your email to finish creating your "
                                         "Ledger account. The link works for 24 hours.") + _button(url, "Confirm email")))


def already_registered(to: str, name: str) -> None:
    url = f"{config.settings().app_url}/sign-in"
    reset = f"{config.settings().app_url}/forgot"
    send(to, "You already have a Ledger account",
         f"Hi {name},\n\nSomeone (hopefully you) tried to sign up with this email, but you already have an "
         f"account. Sign in: {url}\nForgot your password? {reset}",
         _wrap("You already have an account", _p(f"Hi {html.escape(name)}, someone tried to sign up with this email, "
                                                 "but it already has a Ledger account.") + _button(url, "Sign in")
               + _p(f'Forgot your password? <a href="{html.escape(reset)}" style="color:#0066cc">Reset it</a>.')))


def reset_password(to: str, name: str, token: str) -> None:
    url = link("reset", token)
    send(to, "Reset your Ledger password",
         f"Hi {name},\n\nChoose a new password here:\n{url}\n\nThe link works for 30 minutes, once. "
         "If you didn't ask for this, your password hasn't changed.",
         _wrap("Reset your password", _p(f"Hi {html.escape(name)}, use this link to choose a new password. It works "
                                         "once, for 30 minutes.") + _button(url, "Choose a new password")
               + _p("If you didn't ask for this, your password hasn't changed.")))


def sign_in_link(to: str, name: str, token: str) -> None:
    url = link("signin-link", token)
    send(to, "Your Ledger sign-in link",
         f"Hi {name},\n\nSign in to Ledger with this link:\n{url}\n\nIt works once, for 15 minutes.",
         _wrap("Sign in to Ledger", _p(f"Hi {html.escape(name)}, here's your sign-in link. It works once, "
                                       "for 15 minutes.") + _button(url, "Sign in")))


def deletion_scheduled(to: str, name: str, when: str) -> None:
    url = f"{config.settings().app_url}/sign-in"
    send(to, "Your Ledger account will be deleted",
         f"Hi {name},\n\nYour account and all its data will be deleted on {when}. "
         f"Changed your mind? Sign in before then to keep it: {url}",
         _wrap("Your account will be deleted", _p(f"Hi {html.escape(name)}, your account and everything in it will "
                                                  f"be deleted on <b>{html.escape(when)}</b>.")
               + _p("Changed your mind? Sign in before then to keep it.") + _button(url, "Keep my account")))


def reminder(to: str, name: str) -> None:
    url = config.settings().app_url
    send(to, "Anything to log today?",
         f"Hi {name},\n\nYou haven't logged anything in Ledger today. It takes a few seconds: {url}",
         _wrap("Anything to log today?", _p(f"Hi {html.escape(name)}, you haven't logged anything today. "
                                            "It only takes a few seconds.") + _button(url, "Open Ledger")))


def monthly_report(to: str, name: str, month_name: str, lines: list[str], url: str) -> None:
    body = "".join(_p(html.escape(line)) for line in lines)
    send(to, f"Your {month_name} in Ledger",
         f"Hi {name},\n\nHere's your {month_name}:\n\n" + "\n".join(f"- {line}" for line in lines) + f"\n\n{url}",
         _wrap(f"Your {month_name}", body + _button(url, "See the details")))


def feedback(to: str, from_email: str, message: str) -> None:
    send(to, "Ledger feedback", f"From: {from_email}\n\n{message}")
