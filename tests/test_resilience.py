"""When things go wrong: a page that breaks shows a way out, an Add dialog survives the connection
dropping, and text stays readable in both themes.

Every test runs on its own throwaway database with a made-up account.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import auth  # noqa: E402
import db  # noqa: E402
import ui  # noqa: E402

ME: dict = {}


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


def run_app(page: str | None = None) -> AppTest:
    at = AppTest.from_file(str(ROOT / "overview.py"), default_timeout=30)
    at.session_state["auth_token"] = ME["token"]
    at.run()
    if page:
        at.switch_page(page).run()
    return at


def text(at: AppTest) -> str:
    return " ".join(m.value for m in at.markdown)


# ------------------------------------------------------------------ a page that breaks

@pytest.mark.parametrize("page", [None, "views/analytics.py", "views/forecast.py", "views/insights.py"])
def test_a_broken_page_says_so_and_keeps_a_way_out(monkeypatch, caplog, page):
    db.add_expense(ME["id"], 450, "Transport", "Cab", ui.clock.today_date(), "UPI")
    at = run_app(page)
    assert not at.exception

    def broken(*_args, **_kwargs):
        raise RuntimeError("secret detail 4821")
    monkeypatch.setattr(ui, "load_expenses", broken)
    with caplog.at_level(logging.ERROR, logger="ledger.app"):
        at.run()
    assert not at.exception, "the error screen, not Streamlit's red box"
    page_text = text(at)
    assert "Something went wrong on this page" in page_text
    assert "Nothing you saved is lost" in page_text
    assert "secret detail" not in page_text                     # details stay in the server log
    assert at.button(key="err_retry").label == "Try again"
    record = next(r for r in caplog.records if r.name == "ledger.app")
    assert "RuntimeError" in record.getMessage()
    code = record.getMessage().split("[")[1].split("]")[0]
    assert f"<b>{code}</b>" in page_text                         # the code on screen finds the log line

    monkeypatch.undo()                                           # fixed: Try again brings the page back
    monkeypatch.setenv("LEDGER_DB", str(Path.cwd() / "ledger.db"))
    at.button(key="err_retry").click().run()
    assert "Something went wrong" not in text(at)
    assert not at.exception


def test_stop_and_rerun_are_not_mistaken_for_errors():
    # Signing out calls st.rerun, which must pass through the error screen untouched.
    at = run_app()
    at.button(key="acct_sign_out").click().run()
    assert not at.exception
    assert "Something went wrong" not in text(at)


# ------------------------------------------------------------------ the connection drops

def test_an_open_add_dialog_survives_a_full_rerun():
    at = run_app()
    at.button(key="nav_add").click().run()
    at.text_input(key="add_amount_0").input("85").run()
    at.run()                                                     # what a reconnect does: rerun everything
    assert not at.exception
    assert at.button(key="add_submit").label == "Add expense"    # still open
    assert at.text_input(key="add_amount_0").value == "85"       # and still holds what was typed


def test_a_closed_add_dialog_stays_closed():
    at = run_app()
    at.button(key="nav_add").click().run()
    at.session_state["add_open"] = None                          # what dismissing it does (see _add_closed)
    at.run()
    assert not [b for b in at.button if b.key == "add_submit"]


def test_dismissing_forgets_the_dialog(monkeypatch):
    state = {"add_open": "add"}
    monkeypatch.setattr(ui.st, "session_state", state)
    ui._add_closed()
    assert "add_open" not in state


def test_a_saved_expense_closes_the_dialog_for_good():
    at = run_app()
    at.button(key="nav_add").click().run()
    at.text_input(key="add_amount_0").input("85").run()
    at.text_input(key="add_desc_0").input("Uber home").run()
    at.selectbox(key="add_cat_0").select("Transport").run()
    at.selectbox(key="add_pay_0").select("UPI").run()
    at.button(key="add_submit").click().run()
    assert not at.exception
    assert len(db.list_expenses(ME["id"])) == 1
    at.run()
    assert not [b for b in at.button if b.key == "add_submit"], "it must not reopen"
    assert len(db.list_expenses(ME["id"])) == 1


# ------------------------------------------------------------------ readable in both themes

@pytest.mark.parametrize("theme", ["light", "dark"])
def test_secondary_and_muted_text_reach_four_and_a_half_to_one(theme):
    t = ui.THEMES[theme]
    for ink in ("ink", "ink2", "ink3", "link", "positive", "negative"):
        for surface in ("bg", "alt", "card", "tile"):
            ratio = ui._contrast(ui._rgb(t[ink]), ui._rgb(t[surface]))
            assert ratio >= 4.5, f"{theme}: {ink} on {surface} is {ratio:.2f}:1"


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_field_edges_reach_three_to_one(theme):
    t = ui.THEMES[theme]
    for surface in ("bg", "alt", "tile"):
        assert ui._contrast(ui._rgb(t["edge"]), ui._rgb(t[surface])) >= 3, surface


def test_reduced_motion_stills_everything():
    at = run_app()
    css = next(m.value for m in at.markdown if "<style>" in m.value)
    block = css.split("@media (prefers-reduced-motion: reduce)")[-1]
    assert "*, *::before, *::after" in block and "animation-duration: .01ms" in block
