import os
import re
from datetime import date, timedelta

os.environ["LEDGER_ENV"] = "test"

import pyotp

H = {"X-Ledger-Client": "test"}
PW = "mango lassi please"


def last_token(c) -> str:
    from email import message_from_bytes
    msg = message_from_bytes(sorted(c.outbox.glob("*.eml"))[-1].read_bytes())
    text = msg.get_body(("plain",)).get_content() if hasattr(msg, "get_body") else ""
    if not text:
        text = next(p.get_payload(decode=True).decode() for p in msg.walk() if p.get_content_type() == "text/plain")
    return re.search(r"token=([\w-]+)", text).group(1)


def signup(c, email="riya@example.com"):
    r = c.post("/api/auth/signup", json={"name": "Riya", "email": email, "password": PW})
    assert r.json()["status"] == "check_email"
    r = c.post("/api/auth/verify", json={"token": last_token(c)}, headers=H)
    assert r.status_code == 200, r.text
    return r


def test_signup_never_reveals_accounts_and_needs_verification(client):
    signup(client)
    again = client.post("/api/auth/signup", json={"name": "X", "email": "riya@example.com", "password": PW})
    assert again.json()["status"] == "check_email"
    client.cookies.clear()
    client.post("/api/auth/signup", json={"name": "B", "email": "b@example.com", "password": PW})
    r = client.post("/api/auth/signin", json={"email": "b@example.com", "password": PW})
    assert r.status_code == 403


def test_cookie_needs_client_header_for_writes(client):
    signup(client)
    assert client.get("/api/auth/me").json()["name"] == "Riya"
    assert client.post("/api/expenses", json={}).status_code == 403


def test_expense_flow_and_analytics(client):
    signup(client)
    me_cats = client.get("/api/expenses/guess", params={"description": "uber to airport"}).json()
    assert me_cats["category_id"]
    today = date.today()
    ids = []
    for i, (amt, d) in enumerate([(120.5, "chai"), (300, "uber"), (99, "chai")]):
        r = client.post("/api/expenses", headers=H, json={"amount": amt, "description": d, "category_id": 1,
                                                          "account_id": 1, "date": str(today - timedelta(days=i))})
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    assert r.json()["amount_minor"] == 9900
    page = client.get("/api/expenses", params={"q": "chai"}).json()
    assert page["total"] == 2 and page["day_totals"]
    client.delete(f"/api/expenses/{ids[0]}", headers=H)
    assert client.get("/api/expenses").json()["total"] == 2
    client.post(f"/api/expenses/{ids[0]}/restore", headers=H)
    assert client.get("/api/expenses", params={"sort": "amount"}).json()["items"][0]["amount"] == 300
    a = client.get("/api/analytics").json()
    assert a["tiles"]["count"] >= 1
    assert client.get("/api/forecast").json()["stage"] == "learning"
    assert "changes" in client.get("/api/insights").json()
    assert client.get("/api/expenses/recent").json()[0]["description"] == "chai"
    assert client.get(f"/api/expenses/{ids[1]}").json()["description"] == "uber"
    assert client.get("/api/expenses/guess", params={"description": "chai"}).status_code == 200


def test_other_users_data_is_invisible(client):
    signup(client)
    r = client.post("/api/expenses", headers=H, json={"amount": 5, "category_id": 1, "date": str(date.today())})
    eid = r.json()["id"]
    client.cookies.clear()
    signup(client, "other@example.com")
    assert client.patch(f"/api/expenses/{eid}", headers=H, json={"amount": 1}).status_code == 404
    assert client.post("/api/expenses", headers=H,
                       json={"amount": 5, "category_id": 1, "date": str(date.today())}).status_code == 422


def test_lockout_is_per_email_and_ip(client):
    signup(client)
    for _ in range(3):
        assert client.post("/api/auth/signin", json={"email": "riya@example.com", "password": "nope"}).status_code == 401
    # After three failures a CAPTCHA is asked for (none configured, so it passes) until five lock the pair.
    for _ in range(2):
        client.post("/api/auth/signin", json={"email": "riya@example.com", "password": "nope"})
    assert client.post("/api/auth/signin", json={"email": "riya@example.com", "password": PW}).status_code == 429


def test_two_factor(client):
    signup(client)
    secret = client.post("/api/auth/two-factor/setup", headers=H).json()["secret"]
    codes = client.post("/api/auth/two-factor/enable", headers=H,
                        json={"code": pyotp.TOTP(secret).now()}).json()["backup_codes"]
    client.cookies.clear()
    r = client.post("/api/auth/signin", json={"email": "riya@example.com", "password": PW, "client": "ios"}).json()
    assert r["status"] == "two_factor"
    r = client.post("/api/auth/signin/two-factor", json={"challenge": r["challenge"], "code": codes[0], "client": "ios"})
    token = r.json()["token"]
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()["two_factor"]


def test_reset_signs_out_everywhere(client):
    signup(client)
    client.post("/api/auth/reset", json={"email": "riya@example.com"})
    assert client.post("/api/auth/reset/use", json={"token": last_token(client),
                                                    "password": "a new long passphrase"}).status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_a_guess_of_a_newer_category_falls_back_to_its_old_home(client):
    signup(client)
    cats = {c["name"]: c["id"] for c in client.get("/api/categories").json()}
    assert "Groceries" not in cats, "this account has the original six"
    guess = client.get("/api/expenses/guess", params={"description": "blinkit"}).json()
    assert guess["category_id"] == cats["Food & Drinks"]
    assert client.get("/api/expenses/guess", params={"description": "house rent"}).json()["category_id"] == cats["Services"]
