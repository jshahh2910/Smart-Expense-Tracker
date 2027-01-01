"""Security tests: passwords, sign-in, sessions, lockout, data isolation, input
handling, and the sign-in flow in the running app.

Each test uses its own temporary database.
"""

from __future__ import annotations

import email
import email.policy
import re
import smtplib
import socket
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
import mail  # noqa: E402
import setup_email  # noqa: E402

REAL_SECRETS_SECTION = mail._secrets_section   # the fixture below swaps it out; some tests need it back

PASSWORD = "correct horse battery"
SIGN_IN = "FormSubmitter:sign_in-Sign in"
SIGN_UP = "FormSubmitter:sign_up-Create account"


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LEDGER_DB", str(tmp_path / "ledger.db"))
    # Never send real email from tests: no mail server, so emails land in tmp_path/outbox.
    monkeypatch.setattr(mail, "_secrets_section", lambda name: {})
    for var in ("LEDGER_SMTP_HOST", "LEDGER_STREAMLIT_URL"):
        monkeypatch.delenv(var, raising=False)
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
    return "Sign in to Ledger" in page_text(at) or "Create your account" in page_text(at)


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
    assert "Asha" in page_text(at), "lands in the app as Asha (the greeting may come and go)"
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


def test_sign_up_reports_every_problem_at_once():
    problems = auth.sign_up_problems("asha@", "  ", "abc")
    assert set(problems) == {"name", "email", "password"}
    assert "8 characters" in problems["password"]
    make_user()
    assert auth.sign_up_problems("asha@example.com", "Asha", PASSWORD) == {
        "email": "There's already an account for this email. Sign in instead."}
    assert auth.sign_up_problems("ben@example.com", "Ben", PASSWORD) == {}


def test_sign_up_form_shows_the_rule_first_and_each_problem_under_its_field():
    at = app()
    at.run()
    at.button(key="to_sign_up").click().run()
    notes = [m.value for m in at.markdown if m.value.startswith('<p class="auth-field-note')]
    assert len(notes) == 1 and "At least 8 characters" in notes[0] and " bad" not in notes[0], \
        "the password rule is in sight before you type"
    at.button(key=SIGN_UP).click().run()       # everything empty
    bad = [m.value for m in at.markdown if m.value.startswith('<p class="auth-field-note bad')]
    assert len(bad) == 3, "name, email and password problems all at once, not one per try"
    assert any("Enter your name" in b for b in bad) and any("valid email" in b for b in bad)
    assert not db.get_user_by_email("")


def test_sign_up_can_only_be_asked_so_often_whether_an_email_is_taken(monkeypatch):
    make_user()                                            # asha@example.com has an account
    for i in range(auth.MAX_SIGNUPS_PER_IP - 1):
        assert auth.sign_up_problems(f"probe{i}@example.com", "P", PASSWORD, ip="1.2.3.4") == {}
    for _ in range(3):                                     # a form with mistakes asks nothing, so isn't counted
        assert "form" not in auth.sign_up_problems("asha@example.com", "P", "short", ip="1.2.3.4")
    assert "email" in auth.sign_up_problems("asha@example.com", "P", PASSWORD, ip="1.2.3.4")   # the 10th
    limited = auth.sign_up_problems("asha@example.com", "P", PASSWORD, ip="1.2.3.4")
    assert set(limited) == {"form"} and "Too many sign-up attempts" in limited["form"], \
        "past the limit it no longer says whether the email is taken"
    assert "email" in auth.sign_up_problems("asha@example.com", "P", PASSWORD, ip="5.6.7.8"), "other addresses go on"
    with pytest.raises(auth.AuthError, match="Too many sign-up attempts"):
        auth.sign_up("new@example.com", "New", PASSWORD, ip="1.2.3.4")
    assert not db.get_user_by_email("new@example.com")

    # Without an address (this computer, or behind a proxy), all sign-ups share one limit.
    monkeypatch.setattr(auth, "MAX_SIGNUPS_IN_ALL", db.recent_failures("signup:any", 3600)[0] + 1)
    assert auth.sign_up_problems("probe@example.com", "P", PASSWORD) == {}
    assert "form" in auth.sign_up_problems("probe2@example.com", "P", PASSWORD)


def test_sign_up_form_says_when_there_have_been_too_many(monkeypatch):
    monkeypatch.setattr(auth, "MAX_SIGNUPS_IN_ALL", 0)
    at = app()
    at.run()
    at.button(key="to_sign_up").click().run()
    at.text_input(key="su_name").input("Ben Ortiz")
    at.text_input(key="su_email").input("ben@example.com")
    at.text_input(key="su_password").input(PASSWORD)
    at.button(key=SIGN_UP).click().run()
    assert "Too many sign-up attempts" in page_text(at)
    assert not db.get_user_by_email("ben@example.com")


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


# ------------------------------------------------------------ forgotten passwords

NEW_PASSWORD = "a brand new phrase"
RESET_LINK = re.compile(r"\?reset=([A-Za-z0-9_-]+)")


def outbox_files(root: Path) -> list[Path]:
    box = root / "outbox"
    return sorted(box.glob("*.eml")) if box.exists() else []


def last_reset_token(root: Path) -> str:
    raw = outbox_files(root)[-1].read_bytes()
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    text = msg.get_body(("plain",)).get_content()
    return RESET_LINK.search(text).group(1)


def test_a_reset_link_sets_a_new_password(fresh_db):
    make_user()
    auth.request_password_reset("Asha@Example.com ")
    user = auth.reset_password(last_reset_token(fresh_db), NEW_PASSWORD)
    assert user["email"] == "asha@example.com"
    assert auth.authenticate("asha@example.com", NEW_PASSWORD)
    with pytest.raises(auth.AuthError):
        auth.authenticate("asha@example.com", PASSWORD)


def test_the_email_goes_to_the_account_and_points_at_the_app(fresh_db, monkeypatch):
    monkeypatch.setenv("LEDGER_STREAMLIT_URL", "https://ledger.example.com/")
    make_user(name="<b>Asha</b> Rao")
    auth.request_password_reset("asha@example.com")
    msg = email.message_from_bytes(outbox_files(fresh_db)[-1].read_bytes(), policy=email.policy.default)
    assert msg["To"] == "asha@example.com" and "Reset" in msg["Subject"]
    body = msg.get_body(("html",)).get_content()
    assert "https://ledger.example.com/?reset=" in body
    assert "<b>Asha</b>" not in body and "&lt;b&gt;Asha&lt;/b&gt;" in body   # the name is escaped


def test_unknown_emails_get_no_email_and_no_hint(fresh_db):
    auth.request_password_reset("nobody@example.com")     # no error: same response as a real account
    assert outbox_files(fresh_db) == []


def test_malformed_emails_are_refused():
    with pytest.raises(auth.AuthError, match="email"):
        auth.request_password_reset("not an email")


def test_reset_links_work_only_once(fresh_db):
    make_user()
    auth.request_password_reset("asha@example.com")
    token = last_reset_token(fresh_db)
    auth.reset_password(token, NEW_PASSWORD)
    with pytest.raises(auth.AuthError, match="expired or was already used"):
        auth.reset_password(token, "yet another phrase")


def test_reset_links_expire(fresh_db, monkeypatch):
    make_user()
    monkeypatch.setattr(auth, "RESET_TTL", -1)
    auth.request_password_reset("asha@example.com")
    token = last_reset_token(fresh_db)
    assert auth.reset_link_user(token) is None
    with pytest.raises(auth.AuthError, match="expired"):
        auth.reset_password(token, NEW_PASSWORD)


def test_only_the_newest_reset_link_works(fresh_db):
    make_user()
    auth.request_password_reset("asha@example.com")
    first = last_reset_token(fresh_db)
    auth.request_password_reset("asha@example.com")
    second = last_reset_token(fresh_db)
    assert first != second
    assert auth.reset_link_user(first) is None
    assert auth.reset_link_user(second)["email"] == "asha@example.com"


def test_a_weak_new_password_is_refused_and_the_link_still_works(fresh_db):
    make_user()
    auth.request_password_reset("asha@example.com")
    token = last_reset_token(fresh_db)
    with pytest.raises(auth.AuthError, match="at least 8"):
        auth.reset_password(token, "short")
    assert auth.reset_password(token, NEW_PASSWORD)


def test_resetting_signs_out_everywhere_and_lifts_the_lockout(fresh_db):
    uid = make_user()
    old_session = auth.issue_session(uid)
    for _ in range(auth.MAX_FAILS_PER_EMAIL):
        with pytest.raises(auth.AuthError):
            auth.authenticate("asha@example.com", "wrong guess here")
    auth.request_password_reset("asha@example.com")
    auth.reset_password(last_reset_token(fresh_db), NEW_PASSWORD)
    assert db.session_user(auth.token_hash(old_session)) is None
    assert auth.authenticate("asha@example.com", NEW_PASSWORD)     # not locked any more


def test_only_a_hash_of_the_reset_token_is_stored(fresh_db):
    make_user()
    auth.request_password_reset("asha@example.com")
    token = last_reset_token(fresh_db)
    with sqlite3.connect(fresh_db / "ledger.db") as con:
        stored = [r[0] for r in con.execute("SELECT token_hash FROM password_resets")]
    assert stored == [auth.token_hash(token)] and token not in stored


def test_reset_emails_are_rate_limited(fresh_db):
    make_user()
    for _ in range(auth.MAX_RESETS_PER_EMAIL + 2):
        auth.request_password_reset("asha@example.com")          # quietly stops sending
    assert len(outbox_files(fresh_db)) == auth.MAX_RESETS_PER_EMAIL


def test_one_address_asking_for_many_resets_is_slowed_down():
    for i in range(auth.MAX_RESETS_PER_IP):
        auth.request_password_reset(f"person{i}@example.com", ip="203.0.113.9")
    with pytest.raises(auth.AuthError, match="Too many requests"):
        auth.request_password_reset("one-more@example.com", ip="203.0.113.9")


def test_forged_or_garbled_tokens_are_rejected():
    for token in (None, "", "short", "x" * 300, "../../etc/passwd", "a" * 43):
        assert auth.reset_link_user(token) is None


def test_forgot_password_appears_after_a_wrong_password_and_sends_a_link(fresh_db):
    make_user()
    at = app()
    at.run()
    assert at.button(key="to_forgot") is not None                 # the quiet link is always there
    at.text_input(key="si_email").input("asha@example.com")
    at.text_input(key="si_password").input("not my password")
    at.button(key=SIGN_IN).click().run()
    assert "Forgot your password?" in page_text(at)                # the card pops up after a failure
    at.button(key="forgot_cta").click().run()
    assert "Reset your password" in page_text(at)
    assert at.text_input(key="fp_email").value == "asha@example.com"   # carried over from sign-in
    at.button(key="FormSubmitter:forgot-Send reset link").click().run()
    assert not at.exception
    assert "Check your email" in page_text(at) and "asha@example.com" in page_text(at)
    assert len(outbox_files(fresh_db)) == 1


def test_the_emailed_link_opens_the_reset_page_and_signs_you_in(fresh_db):
    make_user()
    auth.request_password_reset("asha@example.com")
    at = app()
    at.query_params["reset"] = last_reset_token(fresh_db)
    at.run()
    assert "Choose a new password" in page_text(at) and "asha@example.com" in page_text(at)
    at.text_input(key="rp_password").input(NEW_PASSWORD)
    at.text_input(key="rp_confirm").input(NEW_PASSWORD)
    at.button(key="FormSubmitter:reset-Save new password").click().run()
    assert not at.exception
    assert not on_sign_in_page(at) and "Choose a new password" not in page_text(at)
    assert db.session_user(auth.token_hash(at.session_state["auth_token"]))
    assert "reset" not in at.query_params                          # the spent token leaves the address bar
    assert auth.authenticate("asha@example.com", NEW_PASSWORD)


def test_mismatched_passwords_on_the_reset_page_change_nothing(fresh_db):
    make_user()
    auth.request_password_reset("asha@example.com")
    token = last_reset_token(fresh_db)
    at = app()
    at.query_params["reset"] = token
    at.run()
    at.text_input(key="rp_password").input(NEW_PASSWORD)
    at.text_input(key="rp_confirm").input(NEW_PASSWORD + "x")
    at.button(key="FormSubmitter:reset-Save new password").click().run()
    assert "match. Type the same one twice" in page_text(at)
    assert auth.authenticate("asha@example.com", PASSWORD)          # old password still works
    assert auth.reset_link_user(token)                              # and so does the link


def test_an_expired_link_offers_a_new_one():
    at = app()
    at.query_params["reset"] = "x" * 43
    at.run()
    assert "This link has expired" in page_text(at)
    at.button(key="reset_new").click().run()
    assert "Reset your password" in page_text(at)


# ------------------------------------------------------------ sending email

def test_email_settings_come_from_the_secrets_file(fresh_db, monkeypatch):
    secrets_file = fresh_db / "secrets.toml"
    secrets_file.write_text('[smtp]\nhost = "smtp.gmail.com"\nuser = "me@gmail.com"\npassword = "abcdabcdabcdabcd"\n'
                            '[app]\nurl = "https://ledger.example.com/"\n')
    monkeypatch.setattr(mail, "SECRETS", secrets_file)
    monkeypatch.setattr(mail, "_secrets_section", REAL_SECRETS_SECTION)
    s = mail.settings()
    assert mail.configured() and s["port"] == 587 and s["starttls"]
    assert s["from"] == "Ledger <me@gmail.com>"          # Gmail only sends from the signed-in account
    assert mail.app_url() == "https://ledger.example.com"


def test_a_failed_send_is_kept_in_the_outbox(fresh_db, monkeypatch):
    with socket.socket() as probe:                        # a port nothing is listening on
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setenv("LEDGER_SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("LEDGER_SMTP_PORT", str(port))
    monkeypatch.setattr(mail, "BACKGROUND", False)
    make_user()
    auth.request_password_reset("asha@example.com")       # no error shown to the visitor
    assert len(outbox_files(fresh_db)) == 1


def test_setup_keeps_other_secrets_and_replaces_old_email_settings(fresh_db, monkeypatch):
    import tomllib

    secrets_file = fresh_db / ".streamlit" / "secrets.toml"
    secrets_file.parent.mkdir()
    secrets_file.write_text('[auth]\ncookie_secret = "keep me"\n\n[smtp]\nhost = "old.example.com"\n\n'
                            '[auth.google]\nclient_id = "abc"\n')
    monkeypatch.setattr(setup_email, "SECRETS", secrets_file)
    setup_email.save("me@gmail.com", 'pass"word', "http://localhost:8501")
    data = tomllib.loads(secrets_file.read_text())
    assert data["auth"]["cookie_secret"] == "keep me" and data["auth"]["google"]["client_id"] == "abc"
    assert data["smtp"]["host"] == "smtp.gmail.com" and data["smtp"]["password"] == 'pass"word'
    assert data["app"]["url"] == "http://localhost:8501"
    assert secrets_file.stat().st_mode & 0o777 == 0o600


def _run_setup(monkeypatch, fresh_db, deliver, password="abcd efgh ijkl mnop"):
    secrets_file = fresh_db / "secrets.toml"
    monkeypatch.setattr(setup_email, "SECRETS", secrets_file)
    answers = iter(["me@gmail.com", ""])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    monkeypatch.setattr(setup_email.getpass, "getpass", lambda prompt="": password)
    monkeypatch.setattr(setup_email.mail, "deliver", deliver)
    return secrets_file


def test_setup_saves_only_after_a_test_email_goes_out(fresh_db, monkeypatch, capsys):
    sent = []
    secrets_file = _run_setup(monkeypatch, fresh_db, lambda msg, s: sent.append((msg["To"], s["password"])))
    setup_email.main()
    assert sent == [("me@gmail.com", "abcdefghijklmnop")]     # spaces from Google's display removed
    assert "abcdefghijklmnop" in secrets_file.read_text()
    assert "abcdefghijklmnop" not in capsys.readouterr().out   # never printed


def test_setup_saves_nothing_when_gmail_refuses(fresh_db, monkeypatch):
    def refuse(msg, s):
        raise smtplib.SMTPAuthenticationError(535, b"bad credentials")
    secrets_file = _run_setup(monkeypatch, fresh_db, refuse)
    with pytest.raises(SystemExit, match="refused"):
        setup_email.main()
    assert not secrets_file.exists()


# ------------------------------------------------------------- sign-in page copy and controls

def test_sign_in_page_makes_no_privacy_claim_it_cannot_keep(fresh_db):
    # Expenses sit unencrypted in the database, so "visible only to you" isn't true of whoever runs it.
    at = app()
    at.run()
    text = page_text(at).lower()
    assert "track where your money goes" in text
    assert "only to you" not in text and "private to you" not in text


def test_keep_me_signed_in_starts_off(fresh_db):
    # Money on a device that may be shared: a session that outlives the browser is opt-in.
    make_user()
    at = app()
    at.run()
    assert at.checkbox(key="si_remember").value is False
    at.text_input(key="si_email").input("asha@example.com")
    at.text_input(key="si_password").input(PASSWORD)
    at.button(key=SIGN_IN).click().run()
    assert not on_sign_in_page(at) and at.session_state["auth_remember"] is False


def test_forgot_password_in_the_form_carries_the_email_and_drops_the_password(fresh_db):
    at = app()
    at.run()
    at.text_input(key="si_email").input("asha@example.com")
    at.text_input(key="si_password").input("half-remembered")
    at.button(key="to_forgot").click().run()
    assert "Reset your password" in page_text(at)
    assert at.text_input(key="fp_email").value == "asha@example.com"
    assert "si_password" not in at.session_state


def test_the_tab_icon_is_the_ledger_mark():
    import re

    import ui
    assert ui.FAVICON.startswith("<svg") and ui.THEMES["light"]["accent"] in ui.FAVICON

    def shapes(svg):
        return re.findall(r'<rect x="[^"]+" y="[^"]+" width="[^"]+" height="[^"]+" rx="[^"]+"', svg)
    assert shapes(ui.FAVICON) == shapes(ui.brand_mark(20)) and len(shapes(ui.FAVICON)) == 4, \
        "one drawing for the tab and the logo"


def test_signing_up_or_resetting_a_password_does_not_keep_you_signed_in(fresh_db):
    # Only the ticked box on the sign-in form makes a session outlive the browser.
    at = app()
    at.run()
    at.button(key="to_sign_up").click().run()
    at.text_input(key="su_name").input("Ben Ortiz")
    at.text_input(key="su_email").input("ben@example.com")
    at.text_input(key="su_password").input("tea at four o'clock")
    at.button(key=SIGN_UP).click().run()
    assert not on_sign_in_page(at) and at.session_state["auth_remember"] is False

    make_user()
    auth.request_password_reset("asha@example.com")
    at = app()
    at.query_params["reset"] = last_reset_token(fresh_db)
    at.run()
    at.text_input(key="rp_password").input(NEW_PASSWORD)
    at.text_input(key="rp_confirm").input(NEW_PASSWORD)
    at.button(key="FormSubmitter:reset-Save new password").click().run()
    assert not on_sign_in_page(at) and at.session_state["auth_remember"] is False
