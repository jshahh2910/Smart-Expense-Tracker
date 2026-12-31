import io
import json
import zipfile
from datetime import date, timedelta

import pytest

from ledger.domain import imports, schedule
from ledger.tests.test_api import PW, H, signup

TODAY = date.today()


def add(c, amount, cat=1, days_ago=0, **kw):
    r = c.post("/api/expenses", headers=H, json={"amount": amount, "category_id": cat, "account_id": 1,
                                                 "date": str(TODAY - timedelta(days=days_ago)), **kw})
    assert r.status_code == 201, r.text
    return r.json()


# ------------------------------------------------------------------ pure functions

def test_monthly_dates_keep_the_day():
    d = schedule.add_period(date(2027, 1, 31), "monthly", 1, 31)
    assert d == date(2027, 2, 28)
    assert schedule.add_period(d, "monthly", 1, 31) == date(2027, 3, 31)
    assert schedule.due_dates(date(2027, 1, 1), date(2027, 1, 1), "weekly", 1, date(2027, 1, 20)) == [
        date(2027, 1, 1), date(2027, 1, 8), date(2027, 1, 15)]


def test_budget_levels():
    assert schedule.budget_status(1000, 500, date(2027, 1, 31))["level"] == "ok"
    assert schedule.budget_status(1000, 850, date(2027, 1, 31))["level"] == "warn"
    assert schedule.budget_status(1000, 600, date(2027, 1, 5))["level"] == "warn"    # well ahead of pace
    assert schedule.budget_status(1000, 1001, date(2027, 1, 31))["level"] == "over"


def test_import_reads_bank_statements_and_reports_problems():
    csv = ("HDFC BANK statement\nAccount: XXXX\n\n"
           "Date,Narration,Withdrawal Amt,Deposit Amt\n"
           "31/12/26,UPI-SWIGGY,450.00,\n"
           "01/01/27,SALARY,,50000\n"
           "02/01/27,UPI-UBER,\"1,200.50\",\n"
           "bad,THING,10,\n")
    t = imports.read_table(csv.encode(), "s.csv")
    m = imports.guess_mapping(list(t.columns))
    assert m["debit"] == "Withdrawal Amt" and m["description"] == "Narration"
    p = imports.parse(t, m)
    assert [r["kind"] for r in p["rows"]] == ["expense", "income", "expense"]
    assert p["rows"][2]["amount"] == 1200.5
    assert p["problems"] == [{"row": 5, "reason": "date can't be read"}]


def test_import_date_order_and_sign():
    assert imports.date_order(["12/31/2026", "01/02/2027"]) == "mdy"
    assert imports.date_order(["31/12/2026", "01/02/2027"]) == "dmy"
    t = imports.read_table(b"Date,Amount,Description\n2027-01-01,-50,chai\n2027-01-02,-70,metro\n2027-01-03,500,refund\n", "x.csv")
    p = imports.parse(t, imports.guess_mapping(list(t.columns)))
    assert p["spending_sign"] == "negative" and [r["kind"] for r in p["rows"]] == ["expense", "expense", "income"]


# ------------------------------------------------------------------ API

def test_categories_subcategories_roll_up_and_merge(client):
    signup(client)
    sub = client.post("/api/categories", headers=H, json={"name": "Groceries", "color": "#112233", "parent_id": 1}).json()
    assert client.post("/api/categories", headers=H,
                       json={"name": "Deep", "color": "#112233", "parent_id": sub["id"]}).status_code == 422
    assert client.post("/api/categories", headers=H, json={"name": "groceries", "color": "#112233"}).status_code == 409
    add(client, 100, cat=sub["id"])
    cats = client.get("/api/analytics").json()["categories"]
    assert cats[0]["category"] == "Food & Drinks"
    assert client.get("/api/expenses", params={"category_id": 1}).json()["total"] == 1
    assert client.post(f"/api/categories/{sub['id']}/merge", headers=H, json={"into_id": 6}).json()["moved"] == 1


def test_budgets(client):
    signup(client)
    client.put("/api/budgets", headers=H, json={"amount": 1000})
    client.put("/api/budgets", headers=H, json={"category_id": 1, "amount": 100})
    client.put("/api/budgets", headers=H, json={"category_id": 1, "amount": 200})    # replaces, not duplicates
    add(client, 250)
    b = client.get("/api/budgets").json()
    assert len(b) == 2
    food = next(x for x in b if x["category_id"] == 1)
    assert food["level"] == "over" and food["spent"] == 250


def test_recurring_logs_once_and_feeds_suggestions(client):
    signup(client)
    start = TODAY - timedelta(days=40)
    r = client.post("/api/recurring", headers=H, json={"amount": 499, "description": "Netflix", "category_id": 3,
                                                       "start_date": str(start)}).json()
    first = client.get("/api/expenses", params={"q": "netflix"}).json()["total"]
    assert first == 2 and r["next_date"] > str(TODAY)
    from ledger import jobs
    from ledger.store import database
    with database.session_scope() as db:
        jobs.recurring(db)
        jobs.recurring(db)
    assert client.get("/api/expenses", params={"q": "netflix"}).json()["total"] == 2
    client.patch(f"/api/recurring/{r['id']}", headers=H, json={"paused": True})
    assert client.get("/api/recurring").json()[0]["paused"]


def test_income_savings_and_balances(client):
    signup(client)
    client.post("/api/income", headers=H, json={"amount": 50000, "description": "Salary", "account_id": 4,
                                                "date": str(TODAY)})
    add(client, 1000)
    month = client.get("/api/savings", params={"months": 1}).json()[-1]
    assert month["income"] == 50000 and month["rate"] == pytest.approx(0.98)
    bal = {a["name"]: a["balance"] for a in client.get("/api/accounts").json()}
    assert bal["UPI"] == -1000 and bal["Net Banking"] == 50000


def test_splits_and_settling(client):
    signup(client)
    p = client.post("/api/people", headers=H, json={"name": "Aarav"}).json()
    e = add(client, 900, splits=[{"person_id": p["id"], "amount": 450}])
    assert e["my_share"] == 450
    assert client.get("/api/people").json()[0]["balance"] == 450
    add(client, 300, paid_by_id=p["id"], splits=[{"person_id": p["id"], "amount": 100}])
    assert client.get("/api/people").json()[0]["balance"] == 350
    assert client.get("/api/analytics").json()["tiles"]["total"] == 550       # only your share counts
    assert client.post("/api/expenses", headers=H, json={
        "amount": 100, "category_id": 1, "date": str(TODAY),
        "splits": [{"person_id": p["id"], "amount": 150}]}).status_code == 422
    client.post(f"/api/people/{p['id']}/settle", headers=H)
    assert client.get("/api/people").json()[0]["balance"] == 0


def test_foreign_currency_with_given_rate(client):
    signup(client)
    e = add(client, 10, currency="USD", fx_rate="83.25")
    assert e["amount"] == 832.5 and e["original"] == 10 and e["currency"] == "USD"


def test_goals(client):
    signup(client)
    g = client.post("/api/goals", headers=H, json={"name": "Goa trip", "target": 20000}).json()
    g = client.post(f"/api/goals/{g['id']}/entries", headers=H, json={"amount": 5000, "date": str(TODAY)}).json()
    assert g["progress"] == 0.25
    assert client.post(f"/api/goals/{g['id']}/entries", headers=H,
                       json={"amount": -6000, "date": str(TODAY)}).status_code == 422


def test_import_preview_commit_and_no_duplicates(client):
    signup(client)
    f = b"Date,Description,Amount\n" + f"{TODAY:%d/%m/%Y},Uber ride,250\n{TODAY:%d/%m/%Y},Swiggy,300\n".encode()
    prev = client.post("/api/import/preview", headers=H, files={"file": ("x.csv", f, "text/csv")}).json()
    assert len(prev["rows"]) == 2 and prev["rows"][0]["category_id"] == 4      # guessed: Transport
    rows = [{k: r[k] for k in ("key", "date", "amount", "kind", "description", "category_id")} for r in prev["rows"]]
    assert client.post("/api/import/commit", headers=H, json={"rows": rows}).json()["added"]["expense"] == 2
    again = client.post("/api/import/preview", headers=H, files={"file": ("x.csv", f, "text/csv")}).json()
    assert all(r["duplicate"] for r in again["rows"])
    assert client.post("/api/import/commit", headers=H, json={"rows": rows}).json()["skipped"] == 2


def test_export_escapes_formulas(client):
    signup(client)
    add(client, 10, description="=HYPERLINK(\"x\")")
    z = zipfile.ZipFile(io.BytesIO(client.get("/api/export").content))
    assert "'=HYPERLINK" in z.read("expenses.csv").decode()
    assert json.loads(z.read("account.json"))["email"] == "riya@example.com"


def test_receipts_only_accept_images(client):
    signup(client)
    e = add(client, 10)
    assert client.put(f"/api/expenses/{e['id']}/receipt", headers=H,
                      files={"file": ("a.png", b"<script>", "image/png")}).status_code == 415
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
    assert client.put(f"/api/expenses/{e['id']}/receipt", headers=H, files={"file": ("a.png", png, "image/png")}).status_code == 200
    r = client.get(f"/api/expenses/{e['id']}/receipt")
    assert r.content == png and r.headers["content-type"] == "image/png"


def test_delete_account_with_grace_then_purge(client):
    signup(client)
    add(client, 10)
    assert client.post("/api/account/delete", headers=H, json={"password": "wrong"}).status_code == 401
    when = client.post("/api/account/delete", headers=H, json={"password": PW}).json()["delete_after"]
    assert when
    client.post("/api/account/restore", headers=H)
    assert client.get("/api/auth/me").json()["delete_after"] is None
    client.post("/api/account/delete", headers=H, json={"password": PW})
    from sqlalchemy import update

    from ledger import jobs
    from ledger.store import database
    from ledger.store.models import Expense, User, utcnow
    with database.session_scope() as db:
        db.execute(update(User).values(delete_after=utcnow() - timedelta(seconds=1)))
    with database.session_scope() as db:
        assert jobs.purge(db)["accounts"] == 1
        assert db.query(Expense).count() == 0
    assert client.get("/api/auth/me").status_code == 401


def test_preferences_report_feedback_and_backup(client, tmp_path):
    signup(client)
    me = client.patch("/api/preferences", headers=H, json={"theme": "dark", "timezone": "Europe/London",
                                                           "onboarded": True}).json()
    assert me["theme"] == "dark" and me["onboarded"]
    assert client.patch("/api/preferences", headers=H, json={"timezone": "Mars/Base"}).status_code == 422
    add(client, 10)
    assert client.patch("/api/preferences", headers=H, json={"currency": "USD"}).status_code == 409
    assert client.get(f"/api/report/{TODAY:%Y-%m}").json()["count"] == 1
    assert client.post("/api/feedback", headers=H, json={"message": "Love it"}).status_code == 201
    from ledger import config, jobs
    config.configure(backup_dir=tmp_path / "b")
    assert jobs.backup(force=True).endswith(".db")


def test_social_sign_in_off_without_client_ids(client):
    assert client.post("/api/auth/google", json={"id_token": "x"}).status_code == 404


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_period_comparison_is_like_for_like():
    from ledger.domain.metrics import period_range

    start, end, p_start, p_end = period_range("month", "2026-12-15")
    assert (str(start.date()), str(p_start.date()), str(p_end.date())) == ("2026-12-01", "2026-11-01", "2026-11-15")
    _, _, _, p_end = period_range("month", "2027-03-31")           # February is shorter: capped at its end
    assert str(p_end.date()) == "2027-02-28"
