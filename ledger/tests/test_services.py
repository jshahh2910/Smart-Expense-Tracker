from ledger import config
from ledger.config import database_url
from ledger.services import mailer, telemetry


def test_supabase_urls_are_accepted():
    u = database_url("postgres://postgres.abc:pw@aws-0-ap-south-1.pooler.supabase.com:6543/postgres")
    assert u.startswith("postgresql+psycopg://") and u.endswith("?sslmode=require")
    assert database_url("postgresql://u:p@localhost:5432/ledger") == "postgresql+psycopg://u:p@localhost:5432/ledger"
    assert database_url("sqlite:///x.db") == "sqlite:///x.db"


def test_sentry_reports_carry_no_personal_data():
    event = {"request": {"url": "https://x/api/expenses?q=chai", "data": {"amount": 5}, "cookies": {"a": "b"},
                         "headers": {"Authorization": "Bearer t"}},
             "user": {"id": "7", "email": "riya@example.com", "ip_address": "1.2.3.4"},
             "exception": {"values": [{"stacktrace": {"frames": [{"vars": {"password": "x"}}]}}]}}
    out = telemetry._scrub(event, {})
    assert out["request"] == {"url": "https://x/api/expenses"}
    assert out["user"] == {"id": "7"}
    assert "vars" not in out["exception"]["values"][0]["stacktrace"]["frames"][0]


def test_analytics_sends_only_allowed_properties(monkeypatch):
    sent = []

    class Fake:
        def capture(self, event, distinct_id, properties):
            sent.append((event, distinct_id, properties))

    monkeypatch.setattr(telemetry, "_posthog", Fake())
    telemetry.track(7, "expense_added", kind="own", amount=500, description="chai")
    event, uid, props = sent[0]
    assert props == {"kind": "own"} and uid != "7" and len(uid) == 32


def test_resend_is_used_when_its_key_is_set(monkeypatch):
    calls = []

    class R:
        def raise_for_status(self):
            pass

    import httpx
    monkeypatch.setattr(httpx, "post", lambda url, **kw: calls.append((url, kw)) or R())
    old = config.settings()
    config.configure(resend_api_key="re_test")
    try:
        mailer.send("a@example.com", "Hi", "text", "<p>html</p>")
    finally:
        config.configure(resend_api_key=old.resend_api_key)
    url, kw = calls[0]
    assert url == "https://api.resend.com/emails" and kw["json"]["to"] == ["a@example.com"]


def test_legacy_migration_keeps_password_and_is_repeatable(client, tmp_path):
    import sqlite3

    from ledger.migrate_legacy import run
    from ledger.services.security import hash_password

    src = tmp_path / "old.db"
    c = sqlite3.connect(src)
    c.executescript("""
      CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, name TEXT, password_hash TEXT, google_sub TEXT,
                          csv_offer_done INTEGER, created_at TEXT);
      CREATE TABLE expenses (id INTEGER PRIMARY KEY, user_id INTEGER, amount_paise INTEGER, category TEXT,
                             description TEXT, date TEXT, payment_method TEXT, created_at TEXT, updated_at TEXT,
                             deleted_at TEXT, import_key TEXT);""")
    c.execute("INSERT INTO users VALUES (1,'Old@Example.com','Old',?,NULL,1,'2026-12-01T10:00:00+00:00')",
              (hash_password("an old long password"),))
    c.executemany("INSERT INTO expenses VALUES (?,1,?,?,?,?,?,'2026-12-01T10:00:00+00:00',NULL,?,?)", [
        (1, 12050, "Food & Drinks", "chai", "2026-12-01", "UPI", None, None),
        (2, 99900, "Gifts", "", "2026-12-02", "PayLater", None, None),
        (3, 500, "Transport", "metro", "2026-12-03", "Cash", "2026-12-04T00:00:00+00:00", None),
        (4, 700, "Transport", "demo", "2026-12-03", "Cash", None, "demo:1")])
    c.commit()
    c.close()
    first = run(src)
    assert first["users"] == 1 and first["expenses"] == 3 and first["demo_left"] == 1 and first["deleted_kept"] == 1
    assert run(src)["already_moved"] == 3
    r = client.post("/api/auth/signin", json={"email": "old@example.com", "password": "an old long password"})
    assert r.status_code == 200, r.text
    page = client.get("/api/expenses").json()
    assert page["total"] == 2 and {i["amount"] for i in page["items"]} == {120.5, 999.0}
    assert any(c["name"] == "Gifts" for c in client.get("/api/categories").json())


def test_dotenv_loader(tmp_path, monkeypatch):
    from ledger.config import load_dotenv

    f = tmp_path / ".env"
    f.write_text('# comment\nA_ONE=plain # note\nexport A_TWO="has # hash"\nA_THREE=from file\nA_EMPTY=\n')
    monkeypatch.setenv("A_THREE", "from shell")
    monkeypatch.setenv("LEDGER_ENV", "development")
    for k in ("A_ONE", "A_TWO", "A_EMPTY"):
        monkeypatch.delenv(k, raising=False)
    load_dotenv(f)
    import os
    assert (os.environ["A_ONE"], os.environ["A_TWO"], os.environ["A_THREE"], os.environ["A_EMPTY"]) == (
        "plain", "has # hash", "from shell", "")
