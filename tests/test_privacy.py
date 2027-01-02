"""Your data: the privacy page (signed in and signed out), the CSV download, and the policy staying true
to what the code does.

Every test runs on its own throwaway database with a made-up account.
"""

from __future__ import annotations

import csv
import io
import sys
from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import auth  # noqa: E402
import db  # noqa: E402
import ui  # noqa: E402

ME: dict = {}
POLICY = (ROOT / "PRIVACY.md").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LEDGER_DB", str(tmp_path / "ledger.db"))
    monkeypatch.delenv("LEDGER_SMTP_HOST", raising=False)
    ME["id"] = auth.sign_up("asha@example.com", "Asha Rao", "correct horse battery")
    db.mark_csv_offer_done(ME["id"])
    db.set_categories_review_done(ME["id"])
    ME["token"] = auth.issue_session(ME["id"])
    return tmp_path


def text(at: AppTest) -> str:
    return " ".join(m.value for m in at.markdown)


# ------------------------------------------------------------------ the page

def test_privacy_opens_without_signing_in():
    at = AppTest.from_file(str(ROOT / "overview.py"), default_timeout=30)
    at.query_params["privacy"] = ""
    at.run()
    assert not at.exception
    assert "What Ledger keeps" in text(at)
    assert not [t for t in at.text_input if t.label == "Password"], "no sign-in form on the privacy page"
    assert 'href="./"' in text(at)                                   # and a way back


def test_the_sign_in_page_links_to_privacy():
    at = AppTest.from_file(str(ROOT / "overview.py"), default_timeout=30).run()
    assert 'href="?privacy"' in text(at)


def test_privacy_is_a_page_when_signed_in():
    at = AppTest.from_file(str(ROOT / "overview.py"), default_timeout=30)
    at.session_state["auth_token"] = ME["token"]
    at.run()
    at.switch_page("views/privacy.py").run()
    assert not at.exception
    page = text(at)
    assert "What Ledger keeps" in page and 'class="hero-title">Privacy<' in page


# ------------------------------------------------------------------ the download

def test_the_download_is_every_expense_of_yours_and_reads_in_excel():
    other = auth.sign_up("ben@example.com", "Ben Ortiz", "tea at four o'clock")
    db.add_expense(ME["id"], "1850.50", "Groceries", "Sabzi मंडी", date(2026, 12, 30), "UPI")
    db.add_expense(other, 99, "Shopping", "Ben's socks", date(2026, 12, 30), "Card")
    data = ui._export_bytes(ME["id"])
    assert data.startswith("\ufeff".encode())                        # Excel then reads it as UTF-8
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    assert rows[0] == db.CSV_HEADER
    assert rows[1:] == [["1850.50", "Groceries", "Sabzi मंडी", "2026-12-30", "UPI"]]


def test_the_download_comes_back_in_unchanged(tmp_path):
    db.add_expense(ME["id"], 450, "Transport", "=cab", date(2026, 12, 29), "Cash")
    path = tmp_path / "export.csv"
    path.write_bytes(ui._export_bytes(ME["id"]))
    fresh = auth.sign_up("cara@example.com", "Cara Dsouza", "rain on a tin roof")
    report = db.import_csv(fresh, path)
    assert report.added == 1
    row = db.list_expenses(fresh).iloc[0]
    assert (row["description"], row["paise"], row["payment_method"]) == ("=cab", 45000, "Cash")


def test_the_account_menu_offers_the_download_and_privacy():
    at = AppTest.from_file(str(ROOT / "overview.py"), default_timeout=30)
    at.session_state["auth_token"] = ME["token"]
    at.run()
    assert not at.exception
    buttons = [e for e in at.get("download_button")]
    assert buttons and "Download my expenses (CSV)" in str(buttons[0].proto)
    assert "deferred_file_id" in str(buttons[0].proto)             # built only when pressed
    assert "ignore_rerun: true" in str(buttons[0].proto)           # and pressing it leaves the menu open
    links = [str(e.proto) for e in at.get("page_link")]
    assert any("Privacy" in link for link in links)


# ------------------------------------------------------------------ the policy tells the truth

def test_the_policy_names_the_cookies_the_code_sets():
    assert f"`{auth.COOKIE}`" in POLICY
    assert f"`{ui.THEME_COOKIE}`" in POLICY


def test_the_policy_gives_the_times_the_code_uses():
    assert auth.SHORT_TTL == 12 * 3600 and "at most 12 hours" in POLICY
    assert auth.REMEMBER_TTL == 30 * 86400 and "30 days if you tick" in POLICY
    assert auth.RESET_TTL == 30 * 60 and "30 minutes for a reset" in POLICY
    assert auth.CONFIRM_TTL == 24 * 3600 and "24 hours for sign-up" in POLICY
    assert db.UNDO_DAYS == 30 and "restored for 30 days" in POLICY
    assert "deleted after 24 hours" in POLICY                       # login_failures rows (db.record_failure)


def test_every_open_question_is_marked_for_the_owner():
    # Facts only the owner can give stay visibly marked until they're filled in.
    assert POLICY.count("[CONFIRM") >= 4


# ------------------------------------------------------------------ deleting the account

def _delete_app() -> AppTest:
    """The delete-account dialog drawn on every run, as when it's open."""
    def script(root):
        import sys
        sys.path.insert(0, root)
        import auth
        import ui
        auth.require_user()
        ui.delete_account_dialog()

    at = AppTest.from_function(script, args=(str(ROOT),), default_timeout=30)
    at.session_state["auth_token"] = ME["token"]
    return at.run()


def _try(at: AppTest, password: str) -> AppTest:
    at.text_input[0].input(password)
    at.button(key="del_confirm").click().run()
    return at


def test_delete_account_stops_guessing_after_five_tries():
    at = _delete_app()
    for _ in range(auth.MAX_FAILS_PER_EMAIL):
        _try(at, "not my password")
        assert [e.value for e in at.error] == ["That doesn't match. Your account was not deleted."]
    _try(at, "correct horse battery")
    assert [e.value for e in at.error] == ["Too many attempts. Try again in 15 minutes. Your account was not deleted."]
    assert db.get_user(ME["id"]) is not None


def test_delete_account_with_the_right_password_deletes_everything():
    db.add_expense(ME["id"], 450, "Transport", "Cab", date(2026, 12, 30), "UPI")
    _try(_delete_app(), "correct horse battery")
    assert db.get_user(ME["id"]) is None
    assert db.list_expenses(ME["id"]).empty
