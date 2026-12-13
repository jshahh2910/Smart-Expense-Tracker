"""Security tests: passwords, sign-in, sessions, lockout, data isolation, input
handling, and the sign-in flow in the running app.

Each test uses its own temporary database.
"""

from __future__ import annotations

import sqlite3
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import auth  # noqa: E402
import db  # noqa: E402

PASSWORD = "correct horse battery"
SIGN_IN = "FormSubmitter:sign_in-Sign in"
SIGN_UP = "FormSubmitter:sign_up-Create account"


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LEDGER_DB", str(tmp_path / "ledger.db"))
    return tmp_path


def make_user(email="asha@example.com", name="Asha Rao", password=PASSWORD) -> int:
    return auth.sign_up(email, name, password)


def app(token: str | None = None) -> AppTest:
    at = AppTest.from_file(str(ROOT / "overview.py"), default_timeout=30)
    if token:
        at.session_state["auth_token"] = token
    return at


def page_text(at: AppTest) -> str:
    return " ".join(m.value for m in at.markdown)


def on_sign_in_page(at: AppTest) -> bool:
    return "Sign in to Ledger." in page_text(at) or "Create your account." in page_text(at)


# ------------------------------------------------------------------ passwords

def test_passwords_are_hashed_with_a_unique_salt():
    a, b = auth.hash_password(PASSWORD), auth.hash_password(PASSWORD)
    assert a != b, "same password must give different hashes"
    assert PASSWORD not in a and a.startswith("scrypt$")
    assert auth.verify_password(PASSWORD, a)
    assert not auth.verify_password(PASSWORD + "!", a)


def test_broken_or_missing_hashes_never_verify():
    for stored in (None, "", "plain", "md5$abc", "scrypt$x$y$z$bad$bad"):
        assert not auth.verify_password(PASSWORD, stored)


def test_database_never_holds_the_plain_password(fresh_db):
    make_user()
    raw = (fresh_db / "ledger.db").read_bytes()
    assert PASSWORD.encode() not in raw


@pytest.mark.parametrize("password, problem", [
    ("short", "at least 8"),
    ("password123", "too easy"),
    ("aaaaaaaaaa", "too easy"),
    ("asha@example.com", "email"),
    ("x" * 200, "at most"),
])
def test_weak_passwords_are_refused(password, problem):
    with pytest.raises(auth.AuthError, match=problem):
        make_user(password=password)


@pytest.mark.parametrize("email", ["", "asha", "asha@", "@example.com", "a b@example.com", "asha@example"])
def test_invalid_emails_are_refused(email):
    with pytest.raises(auth.AuthError, match="valid email"):
        make_user(email=email)


def test_one_account_per_email_ignoring_case():
    make_user()
    with pytest.raises(auth.AuthError, match="already an account"):
        make_user(email="  ASHA@Example.com ")


# -------------------------------------------------------------------- sign in

def test_sign_in_with_the_right_password():
    uid = make_user()
    assert auth.authenticate("Asha@Example.com", PASSWORD)["id"] == uid


def test_wrong_password_and_unknown_email_get_the_same_message():
    make_user()
    with pytest.raises(auth.AuthError) as wrong:
        auth.authenticate("asha@example.com", "not the password")
    with pytest.raises(auth.AuthError) as unknown:
        auth.authenticate("nobody@example.com", "not the password")
    assert str(wrong.value) == str(unknown.value)


def test_unknown_email_takes_as_long_as_a_real_check():
    """So response time can't be used to discover which emails have accounts."""
    make_user()
    auth._burn_time("warm up")

    def timed(email):
        t = time.perf_counter()
        with pytest.raises(auth.AuthError):
            auth.authenticate(email, "not the password")
        return time.perf_counter() - t

    known, unknown = timed("asha@example.com"), timed("nobody@example.com")
    assert unknown > known * 0.5


def test_five_wrong_passwords_lock_the_account_even_for_the_right_one():
    make_user()
    for _ in range(auth.MAX_FAILS_PER_EMAIL):
        with pytest.raises(auth.AuthError, match="don't match"):
            auth.authenticate("asha@example.com", "guess")
    with pytest.raises(auth.AuthError, match="Too many attempts"):
        auth.authenticate("asha@example.com", PASSWORD)


def test_one_address_trying_many_accounts_gets_locked():
    for i in range(auth.MAX_FAILS_PER_IP):
        with pytest.raises(auth.AuthError):
            auth.authenticate(f"user{i}@example.com", "guess", ip="203.0.113.9")
    make_user()
    with pytest.raises(auth.AuthError, match="Too many attempts"):
        auth.authenticate("asha@example.com", PASSWORD, ip="203.0.113.9")
    assert auth.authenticate("asha@example.com", PASSWORD, ip="198.51.100.1")


def test_a_successful_sign_in_resets_the_counter():
    make_user()
    for _ in range(auth.MAX_FAILS_PER_EMAIL - 1):
        with pytest.raises(auth.AuthError):
            auth.authenticate("asha@example.com", "guess")
    auth.authenticate("asha@example.com", PASSWORD)
    for _ in range(auth.MAX_FAILS_PER_EMAIL - 1):
        with pytest.raises(auth.AuthError, match="don't match"):
            auth.authenticate("asha@example.com", "guess")


def test_google_only_accounts_cannot_sign_in_with_a_password():
    db.create_user("g@example.com", "G", google_sub="google-123")
    with pytest.raises(auth.AuthError, match="Google"):
        auth.authenticate("g@example.com", "")


# ------------------------------------------------------------------- sessions

def test_only_a_hash_of_the_session_token_is_stored(fresh_db):
    token = auth.issue_session(make_user())
    con = sqlite3.connect(fresh_db / "ledger.db")
    stored = [r[0] for r in con.execute("SELECT token_hash FROM sessions")]
    assert stored == [auth.token_hash(token)] and token not in stored
    assert len(token) >= 40, "tokens must be long and random"


def test_expired_sessions_are_rejected():
    uid = make_user()
    db.create_session(auth.token_hash("old"), uid, ttl_seconds=-1)
    assert db.session_user(auth.token_hash("old")) is None


def test_changing_password_signs_out_other_devices():
    uid = make_user()
    here, elsewhere = auth.issue_session(uid), auth.issue_session(uid)
    auth.change_password(db.get_user(uid), PASSWORD, "a new long phrase", keep_token=here)
    assert db.session_user(auth.token_hash(here)) == uid
    assert db.session_user(auth.token_hash(elsewhere)) is None
    assert auth.authenticate("asha@example.com", "a new long phrase")


def test_changing_password_needs_the_current_one():
    uid = make_user()
    with pytest.raises(auth.AuthError, match="current password"):
        auth.change_password(db.get_user(uid), "wrong", "a new long phrase", None)


# ----------------------------------------------------------- data isolation

def test_users_only_see_their_own_expenses():
    asha, ben = make_user(), make_user("ben@example.com", "Ben")
    db.add_expense(asha, 100, "Transport", "Asha's cab", date.today(), "UPI")
    db.add_expense(ben, 200, "Shopping", "Ben's shoes", date.today(), "Card")
    assert list(db.list_expenses(asha)["description"]) == ["Asha's cab"]
    assert list(db.list_expenses(ben)["description"]) == ["Ben's shoes"]


def test_nobody_can_delete_someone_elses_expense():
    asha, ben = make_user(), make_user("ben@example.com", "Ben")
    expense = db.add_expense(asha, 100, "Transport", "Cab", date.today(), "UPI")
    assert db.delete_expense(ben, expense) is False
    assert len(db.list_expenses(asha)) == 1
    assert db.delete_expense(asha, expense) is True


def test_nobody_can_edit_someone_elses_expense():
    asha, ben = make_user(), make_user("ben@example.com", "Ben")
    expense = db.add_expense(asha, 100, "Transport", "Cab", date.today(), "UPI")
    assert db.update_expense(ben, expense, 1, "Other", "hacked", date.today(), "Cash") is False
    row = db.list_expenses(asha).iloc[0]
    assert (row["amount"], row["description"]) == (100, "Cab")


def test_edits_go_through_the_same_checks_as_new_expenses():
    uid = make_user()
    expense = db.add_expense(uid, 100, "Transport", "Cab", date.today(), "UPI")
    for bad in [(-1, "Transport"), (100, "Bitcoin")]:
        with pytest.raises(ValueError):
            db.update_expense(uid, expense, bad[0], bad[1], "x", date.today(), "UPI")
    with pytest.raises(ValueError, match="future"):
        db.update_expense(uid, expense, 100, "Transport", "x", date.today() + timedelta(days=3), "UPI")
    assert db.list_expenses(uid).iloc[0]["amount"] == 100


def test_deleting_an_account_removes_its_expenses_and_sessions():
    uid = make_user()
    db.add_expense(uid, 100, "Transport", "Cab", date.today(), "UPI")
    token = auth.issue_session(uid)
    db.delete_user(uid)
    assert db.get_user(uid) is None
    assert db.list_expenses(uid).empty
    assert db.session_user(auth.token_hash(token)) is None


def test_queries_are_parameterised_against_sql_injection():
    uid = make_user()
    db.add_expense(uid, 50, "Other", "x'); DROP TABLE expenses; --", date.today(), "UPI")
    with pytest.raises(auth.AuthError):
        auth.authenticate("' OR '1'='1", "' OR '1'='1")
    assert db.list_expenses(uid)["description"].tolist() == ["x'); DROP TABLE expenses; --"]


# ------------------------------------------------------------ expense input

@pytest.mark.parametrize("amount", [0, -5, "abc", float("nan"), float("inf"), db.MAX_AMOUNT + 1])
def test_bad_amounts_are_refused(amount):
    with pytest.raises(ValueError):
        db.validate_expense(amount, "Other", "", date.today(), "UPI")


def test_future_dates_and_unknown_choices_are_refused():
    with pytest.raises(ValueError, match="future"):
        db.validate_expense(10, "Other", "", date.today() + timedelta(days=1), "UPI", today=date.today())
    with pytest.raises(ValueError, match="category"):
        db.validate_expense(10, "Bitcoin", "", date.today(), "UPI")
    with pytest.raises(ValueError, match="payment"):
        db.validate_expense(10, "Other", "", date.today(), "Gold coins")


def test_descriptions_are_cleaned_and_capped():
    _, _, desc, _, _ = db.validate_expense(10, "Other", "  Lunch\n\x00with\tteam " + "x" * 500, date.today(), "UPI")
    assert desc.startswith("Lunch with team") and "\x00" not in desc and "\n" not in desc
    assert len(desc) == db.MAX_DESCRIPTION


# ------------------------------------------------------------------- the app

def test_signed_out_visitors_see_only_the_sign_in_page():
    uid = make_user()
    db.add_expense(uid, 999, "Shopping", "Secret purchase", date.today(), "Card")
    at = app()
    at.run()
    assert not at.exception
    assert on_sign_in_page(at)
    assert "Secret purchase" not in page_text(at) and "₹999" not in page_text(at)
    assert not [b for b in at.button if b.key == "nav_add"], "app controls must not render"


def test_a_forged_or_old_token_is_not_accepted():
    make_user()
    at = app(token="made-up-token")
    at.run()
    assert on_sign_in_page(at)


def test_signing_in_through_the_form():
    make_user()
    at = app()
    at.run()
    at.text_input(key="si_email").input("asha@example.com")
    at.text_input(key="si_password").input(PASSWORD)
    at.button(key=SIGN_IN).click().run()
    assert not at.exception
    assert not on_sign_in_page(at)
    assert "Good" in page_text(at) and "Asha" in page_text(at)
    assert db.session_user(auth.token_hash(at.session_state["auth_token"]))


def test_a_wrong_password_shows_an_error_and_stays_signed_out():
    make_user()
    at = app()
    at.run()
    at.text_input(key="si_email").input("asha@example.com")
    at.text_input(key="si_password").input("nope nope nope")
    at.button(key=SIGN_IN).click().run()
    assert on_sign_in_page(at)
    assert "don&#x27;t match" in page_text(at) or "don't match" in page_text(at)


def test_creating_an_account_through_the_form():
    at = app()
    at.run()
    at.button(key="to_sign_up").click().run()
    at.text_input(key="su_name").input("Ben Ortiz")
    at.text_input(key="su_email").input("ben@example.com")
    at.text_input(key="su_password").input("tea at four o'clock")
    at.button(key=SIGN_UP).click().run()
    assert not at.exception
    assert not on_sign_in_page(at)
    assert db.get_user_by_email("ben@example.com")["name"] == "Ben Ortiz"


def test_signing_out_ends_the_session_on_the_server():
    uid = make_user()
    token = auth.issue_session(uid)
    at = app(token)
    at.run()
    at.button(key="acct_sign_out").click().run()
    assert on_sign_in_page(at)
    assert db.session_user(auth.token_hash(token)) is None


def test_html_in_names_and_descriptions_is_shown_as_text():
    attack = '<img src=x onerror="alert(1)">'
    uid = make_user(name=attack)
    db.add_expense(uid, 10, "Other", attack, date.today(), "UPI")
    at = app(auth.issue_session(uid))
    at.run()
    at.button_group(key="tx_range_sel").set_value("All").run()
    html = page_text(at)
    assert "<img" not in html
    assert "&lt;img" in html


def test_first_account_is_offered_the_old_csv_and_others_are_not(fresh_db):
    (fresh_db / "expenses.csv").write_text(
        "amount,category,description,date,payment method\n"
        f"120,Food,Lunch,{date.today():%d/%m/%Y},UPI\n"
        f"80,Transport,Bus,{date.today():%d/%m/%Y},Cash\n"
    )
    first = make_user()
    second = make_user("ben@example.com", "Ben")

    at = app(auth.issue_session(second))
    at.run()
    assert not [b for b in at.button if b.key == "csv_import"]

    token = auth.issue_session(first)
    at = app(token)
    at.run()
    at.button(key="csv_import").click().run()          # opens the review; nothing imported yet
    assert "2 expenses</b> ready to import" in page_text(at)
    assert db.list_expenses(first).empty

    def review(root, path, tok):                         # keep the dialog open to confirm it
        import sys
        sys.path.insert(0, root)
        import streamlit as st
        st.session_state.setdefault("auth_token", tok)
        import auth as a
        import ui
        a.require_user()
        ui.import_dialog(path)

    dlg = AppTest.from_function(review, args=(str(ROOT), str(fresh_db / "expenses.csv"), token), default_timeout=30)
    dlg.run()
    dlg.button(key="imp_confirm").click().run()
    assert sorted(db.list_expenses(first)["description"]) == ["Bus", "Lunch"]
    assert db.list_expenses(second).empty
    at = app(token)
    at.run()
    assert not [b for b in at.button if b.key == "csv_import"], "offer must not come back"
