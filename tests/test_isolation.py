"""Two people, one Ledger: neither can read, change, delete or add to the other's expenses, whatever the
browser sends. Also: what a person types is shown as text (never run as HTML), and an export can't run
as a spreadsheet formula.

Every check goes through the same functions the app uses. The user's id always comes from the signed-in
session on the server; nothing the browser sends can choose it.
"""

from __future__ import annotations

import csv
import io
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import auth  # noqa: E402
import db  # noqa: E402
import mail  # noqa: E402

TODAY = date.today()
XSS = '<img src=x onerror="alert(1)">'


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LEDGER_DB", str(tmp_path / "ledger.db"))
    monkeypatch.setattr(mail, "_secrets_section", lambda name: {})
    monkeypatch.delenv("LEDGER_SMTP_HOST", raising=False)
    return tmp_path


@pytest.fixture
def two():
    a = auth.sign_up("asha@example.com", "Asha Rao", "correct horse battery")
    b = auth.sign_up("ben@example.com", "Ben Ortiz", "tea at four o'clock")
    for uid in (a, b):
        db.mark_csv_offer_done(uid)
    a_exp = db.add_expense(a, 450, "Transport", "Asha's cab to work", TODAY, "UPI")
    b_exp = db.add_expense(b, 1200, "Shopping", "Ben's shoes", TODAY, "Card")
    return {"a": a, "b": b, "a_exp": a_exp, "b_exp": b_exp}


# ------------------------------------------------------------------ reading

def test_each_sees_only_their_own_list(two):
    assert list(db.list_expenses(two["a"])["description"]) == ["Asha's cab to work"]
    assert list(db.list_expenses(two["b"])["description"]) == ["Ben's shoes"]


def test_nobody_can_open_someone_elses_expense_by_its_number(two):
    assert db.get_expense(two["b"], two["a_exp"]) is None
    assert db.get_expense(two["a"], two["a_exp"])["description"] == "Asha's cab to work"


def test_guesses_and_suggestions_learn_only_from_your_own_expenses(two):
    assert all("Ben" not in d for d, _ in db.category_history(two["a"]))
    assert db.last_payment_method(two["a"]) == "UPI" and db.last_payment_method(two["b"]) == "Card"
    # A word no built-in rule knows: only Asha's own history can teach it.
    for _ in range(3):
        db.add_expense(two["a"], 80, "Shopping", "Zorblax refill", TODAY, "UPI")
    assert db.guess_category(two["a"], "zorblax refill") == "Shopping"
    assert db.guess_category(two["b"], "zorblax refill") != "Shopping", "Ben's guesses don't learn from Asha's list"


# ------------------------------------------------------------------ changing

def test_nobody_can_edit_someone_elses_expense(two):
    assert db.update_expense(two["b"], two["a_exp"], 1, "Other", "changed", TODAY, "Cash") is False
    assert db.get_expense(two["a"], two["a_exp"])["description"] == "Asha's cab to work"


def test_nobody_can_delete_or_restore_someone_elses_expense(two):
    assert db.delete_expense(two["b"], two["a_exp"]) is False
    assert db.delete_expense(two["a"], two["a_exp"]) is True
    assert db.restore_expense(two["b"], two["a_exp"]) is False, "Ben can't bring back Asha's deleted expense"
    assert db.restore_expense(two["a"], two["a_exp"]) is True


def test_adding_always_files_the_expense_under_the_signed_in_person(two):
    # The app passes user()["id"], which comes from the session token on the server.
    token_b = auth.issue_session(two["b"])
    at = AppTest.from_file(str(ROOT / "overview.py"), default_timeout=30)
    at.session_state["auth_token"] = token_b
    at.run()
    assert not at.exception
    assert at.session_state["_user"]["id"] == two["b"]
    text = " ".join(m.value for m in at.markdown)
    assert "Ben&#x27;s shoes" in text or "Ben's shoes" in text
    assert "Asha" not in text, "nothing of Asha's on Ben's page"


def test_a_made_up_or_ended_session_gets_nobody(two):
    assert db.session_user(auth.token_hash("x" * 43)) is None
    token = auth.issue_session(two["a"])
    db.delete_sessions(two["a"])
    assert db.session_user(auth.token_hash(token)) is None


def test_deleting_one_account_leaves_the_other_alone(two):
    db.delete_user(two["a"])
    assert db.get_user(two["a"]) is None and db.list_expenses(two["a"]).empty
    assert list(db.list_expenses(two["b"])["description"]) == ["Ben's shoes"]


def test_the_same_file_imported_by_two_people_gives_each_their_own_copy(two, fresh_db):
    path = fresh_db / "shared.csv"
    path.write_text("amount,category,description,date,payment\n99,Transport,Bus,01/12/2026,UPI\n")
    assert db.import_csv(two["a"], path).added == 1
    assert db.import_csv(two["b"], path).added == 1, "Asha's import doesn't block Ben's"
    assert db.import_csv(two["a"], path).added == 0, "but nobody imports the same row twice"
    assert len(db.list_expenses(two["b"])) == 2


# ------------------------------------------------------------------ export

def test_an_export_holds_only_your_own_expenses_with_exact_amounts(two):
    db.add_expense(two["a"], "1234.50", "Food & Drinks", "Dinner", TODAY - timedelta(days=1), "Cash")
    rows = list(csv.reader(io.StringIO(db.export_csv(two["a"]))))
    assert rows[0] == db.CSV_HEADER
    assert [r[2] for r in rows[1:]] == ["Dinner", "Asha's cab to work"], "oldest first, nothing of Ben's"
    assert rows[1][0] == "1234.50" and rows[2][0] == "450.00"


def test_an_export_can_never_run_as_a_spreadsheet_formula(two):
    for i, bad in enumerate(['=HYPERLINK("http://evil.example","x")', "+1+1", "-2+3", "@SUM(A1)", "\tlook"]):
        db.add_expense(two["a"], 10 + i, "Other", bad, TODAY, "Cash")
    descriptions = [r[2] for r in list(csv.reader(io.StringIO(db.export_csv(two["a"]))))[1:]]
    assert all(not d.startswith(("=", "+", "-", "@", "\t")) for d in descriptions), descriptions
    assert "'=HYPERLINK(\"http://evil.example\",\"x\")" in descriptions


def test_an_export_comes_back_in_as_it_was(two, fresh_db):
    db.add_expense(two["a"], 75, "Other", "=not a formula", TODAY, "Cash")
    path = fresh_db / "export.csv"
    path.write_text(db.export_csv(two["a"]))
    new = auth.sign_up("cara@example.com", "Cara", "a quiet morning walk")
    assert db.import_csv(new, path).added == 2
    assert sorted(db.list_expenses(new)["description"]) == ["=not a formula", "Asha's cab to work"]


# ------------------------------------------------------------------ text stays text

def test_what_people_type_is_shown_as_text_not_run_as_html(two):
    db.add_expense(two["a"], 60, "Other", XSS, TODAY, "UPI")
    uid = auth.sign_up("x@example.com", XSS, "a long enough phrase")
    db.mark_csv_offer_done(uid)
    db.add_expense(uid, 60, "Other", XSS, TODAY, "UPI")
    for page in ("views/overview.py", "views/analytics.py", "views/insights.py", "views/forecast.py"):
        at = AppTest.from_file(str(ROOT / "overview.py"), default_timeout=30)
        at.session_state["auth_token"] = auth.issue_session(uid)
        at.run()
        if page != "views/overview.py":
            at.switch_page(page).run()
        assert not at.exception, page
        html = " ".join(m.value for m in at.markdown)
        assert "<img src=x" not in html, f"raw HTML from a description or name reached {page}"
