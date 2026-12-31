"""Turn on real email (password-reset links) for Ledger, using a Gmail account.

Run from the project folder:   python3 setup_email.py

It asks for your Gmail address and a Gmail *app password* (typed at a hidden prompt),
sends you a test email, and only if that works saves the settings to
.streamlit/secrets.toml (which git ignores). Nothing is printed or logged with the password.

Getting an app password (2 minutes):
  1. Turn on 2-Step Verification:  https://myaccount.google.com/signinoptions/twosv
  2. Create an app password:       https://myaccount.google.com/apppasswords
     Name it "Ledger". Google shows 16 letters in four groups; copy them.
"""

from __future__ import annotations

import getpass
import os
import re
import smtplib
import socket
import sys
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import mail  # noqa: E402

SECRETS = mail.SECRETS
HOST, PORT = "smtp.gmail.com", 587


def ask_address() -> str:
    while True:
        address = input("Gmail address to send from: ").strip()
        if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", address):
            return address
        print("  That doesn't look like an email address.")


def toml_str(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def save(address: str, password: str, app_url: str) -> None:
    block = (
        "[smtp]\n"
        f"host = {toml_str(HOST)}\n"
        f"port = {PORT}\n"
        f"user = {toml_str(address)}\n"
        f"password = {toml_str(password)}\n"
        f"from = {toml_str(f'Ledger <{address}>')}\n"
    )
    app_block = f"[app]\nurl = {toml_str(app_url)}\n"
    text = SECRETS.read_text() if SECRETS.exists() else ""
    # Replace any earlier [smtp] / [app] sections; keep everything else (e.g. Google sign-in).
    for name in ("smtp", "app"):
        text = re.sub(rf"(?ms)^\[{name}\]\n.*?(?=^\[|\Z)", "", text)
    text = (text.rstrip() + "\n\n" if text.strip() else "") + block + "\n" + app_block
    SECRETS.parent.mkdir(exist_ok=True)
    SECRETS.write_text(text)
    os.chmod(SECRETS, 0o600)


def main() -> None:
    print(__doc__.split("Getting an app password")[0].strip().splitlines()[0])
    print("\nYou need a Gmail app password, not your normal password:")
    print("  1. Turn on 2-Step Verification: https://myaccount.google.com/signinoptions/twosv")
    print("  2. Create one at:               https://myaccount.google.com/apppasswords\n")
    address = ask_address()
    while True:
        password = re.sub(r"\s+", "", getpass.getpass("App password (hidden, spaces are fine): "))
        if len(password) == 16 and password.isalpha():
            break
        print("  Gmail app passwords are 16 letters. Copy it again from the app passwords page.")
    app_url = input("Address of the app [http://localhost:8501]: ").strip().rstrip("/") or "http://localhost:8501"

    settings = {"host": HOST, "port": PORT, "user": address, "password": password,
                "from": f"Ledger <{address}>", "starttls": True}
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = settings["from"], address, "Ledger can send email now"
    msg.set_content("This is a test from Ledger. Password-reset emails will arrive like this one.")
    print(f"\nSending a test email to {address} ...")
    try:
        mail.deliver(msg, settings)
    except smtplib.SMTPAuthenticationError:
        sys.exit("Gmail refused the sign-in. Check the address, and that this is an app password "
                 "(with 2-Step Verification turned on), not your normal password. Nothing was saved.")
    except (socket.gaierror, TimeoutError, ConnectionError, OSError) as e:
        sys.exit(f"Couldn't reach Gmail ({type(e).__name__}). Check your internet connection. Nothing was saved.")
    except smtplib.SMTPException as e:
        sys.exit(f"Gmail didn't accept the email ({type(e).__name__}). Nothing was saved.")

    save(address, password, app_url)
    where = SECRETS.relative_to(ROOT) if SECRETS.is_relative_to(ROOT) else SECRETS
    print(f"Sent. Settings saved to {where} (private to your user account, ignored by git).")
    print("Check your inbox for the test email. Reset emails from the sign-in page now go out for real.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nCancelled. Nothing was saved.")
