"""Finding an expense: search and filters over the Overview list, the list arriving in pages, and the
Add form offering the categories you used last first.

Every test runs on its own throwaway database with a made-up account.
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import auth  # noqa: E402
import db  # noqa: E402
import ui  # noqa: E402

TODAY = date.today()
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


def add(amount, category, description, days_ago=0, method="UPI"):
    return db.add_expense(ME["id"], amount, category, description, TODAY - timedelta(days=days_ago), method)


def seed():
    add(180, "Food & Drinks", "Coffee with Aarav")
    add(450, "Transport", "Uber to office", method="Card")
    add(2400, "Groceries", "BigBasket order", days_ago=1)
    add(90, "Food & Drinks", "Chai", days_ago=2, method="Cash")
    add(1200, "Shopping", "Myntra kurta", days_ago=40, method="Card")
    add(220, "Food & Drinks", "coffee beans", days_ago=70)


def run_app() -> AppTest:
    at = AppTest.from_file(str(ROOT / "overview.py"), default_timeout=30)
    at.session_state["auth_token"] = ME["token"]
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def rows(at: AppTest) -> int:
    return sum(m.value.count('<div class="tx">') for m in at.markdown)


def summary(at: AppTest) -> str:
    return next((m.value for m in at.markdown if 'class="tx-summary"' in m.value), "")


def page_text(at: AppTest) -> str:
    return " ".join(m.value for m in at.markdown)


# ------------------------------------------------------------------ the rules

def test_typed_amounts_are_read_as_people_write_them():
    assert ui.parse_rupees("1,850") == 185000
    assert ui.parse_rupees("₹500") == 50000
    assert ui.parse_rupees(" 99.5 ") == 9950
    assert ui.parse_rupees("0") == 0
    for nothing in ["", "   ", "abc", "-5", "nan", "inf", None]:
        assert ui.parse_rupees(nothing) is None, nothing


def test_search_matches_every_word_in_any_case():
    seed()
    df = db.list_expenses(ME["id"])
    found = ui.match_expenses(df, "COFFEE")
    assert sorted(found["description"]) == ["Coffee with Aarav", "coffee beans"]
    assert list(ui.match_expenses(df, "coffee aarav")["description"]) == ["Coffee with Aarav"]
    assert len(ui.match_expenses(df, "food")) == 3               # the category counts as text too
    assert ui.match_expenses(df, "(").empty                        # typed as text, never as a pattern
    assert len(ui.match_expenses(df, "   ")) == len(df)            # blank finds everything


def test_filters_narrow_by_category_payment_amount_and_dates():
    seed()
    df = db.list_expenses(ME["id"])
    assert len(ui.match_expenses(df, categories=["Food & Drinks", "Shopping"])) == 4
    assert sorted(ui.match_expenses(df, methods=["Card"])["description"]) == ["Myntra kurta", "Uber to office"]
    assert sorted(ui.match_expenses(df, min_paise=20000, max_paise=50000)["description"]) == ["Uber to office", "coffee beans"]
    assert list(ui.match_expenses(df, min_paise=240000)["description"]) == ["BigBasket order"]   # inclusive
    week = ui.match_expenses(df, start=TODAY - timedelta(days=2), end=TODAY)
    assert len(week) == 4
    one_day = ui.match_expenses(df, start=TODAY - timedelta(days=1), end=TODAY - timedelta(days=1))
    assert list(one_day["description"]) == ["BigBasket order"]
    both = ui.match_expenses(df, "coffee", categories=["Food & Drinks"], start=TODAY - timedelta(days=7), end=TODAY)
    assert list(both["description"]) == ["Coffee with Aarav"]


def test_recent_categories_come_newest_first_and_skip_deleted():
    add(100, "Transport", "Auto")
    add(100, "Food & Drinks", "Lunch")
    gone = add(100, "Health", "Pharmacy")
    add(100, "Shopping", "Socks")
    add(100, "Transport", "Metro")
    db.delete_expense(ME["id"], gone)
    assert db.recent_categories(ME["id"]) == ["Transport", "Shopping", "Food & Drinks"]
    assert db.recent_categories(ME["id"], limit=1) == ["Transport"]


def test_recent_categories_are_only_your_own():
    add(100, "Travel", "Train")
    other = auth.sign_up("ben@example.com", "Ben Ortiz", "tea at four o'clock")
    db.add_expense(other, 100, "Education", "Course", TODAY, "UPI")
    assert db.recent_categories(ME["id"]) == ["Travel"]
    assert db.recent_categories(other) == ["Education"]


# ------------------------------------------------------------------ the Add form

def _dialog_app() -> AppTest:
    def script(root):
        import sys
        sys.path.insert(0, root)
        import auth
        import ui
        auth.require_user()
        ui.add_dialog()

    at = AppTest.from_function(script, args=(str(ROOT),), default_timeout=30)
    at.session_state["auth_token"] = ME["token"]
    return at


def test_add_form_offers_your_recent_categories_first():
    add(100, "Health", "Pharmacy")
    add(100, "Travel", "Train")
    at = _dialog_app().run()
    options = at.selectbox(key="add_cat_0").options
    assert options[:2] == ["Travel", "Health"]
    assert sorted(options) == sorted(db.CATEGORIES)                # every category is still there, once
    assert at.selectbox(key="add_cat_0").value is None             # and none is picked for you


def test_add_form_keeps_the_usual_order_before_any_expense():
    at = _dialog_app().run()
    assert at.selectbox(key="add_cat_0").options == db.CATEGORIES


# ------------------------------------------------------------------ search and filters on Overview

def test_search_narrows_the_list_and_says_so():
    seed()
    at = run_app()
    at.button_group(key="tx_range_sel").set_value("All").run()
    assert rows(at) == 6
    at.text_input(key="tx_q").input("coffee").run()
    assert not at.exception
    assert rows(at) == 2
    assert "2 expenses match" in summary(at) and "₹400" in summary(at)


def test_search_stays_inside_the_chosen_period():
    seed()
    at = run_app()                                                 # This month by default
    at.text_input(key="tx_q").input("coffee").run()
    assert rows(at) == 1 and "1 expense matches" in summary(at)


def test_nothing_found_explains_and_offers_a_way_back():
    seed()
    at = run_app()
    at.button_group(key="tx_range_sel").set_value("All").run()
    at.text_input(key="tx_q").input("zorblax").run()
    assert rows(at) == 0
    assert "No expenses match" in page_text(at)
    at.button(key="tx_clear_empty").click().run()
    assert at.text_input(key="tx_q").value == ""
    assert rows(at) == 6


def test_category_payment_and_amount_filters():
    seed()
    at = run_app()
    at.button_group(key="tx_range_sel").set_value("All").run()
    at.multiselect(key="tx_f_cat_0").select("Food & Drinks").run()
    assert rows(at) == 3
    at.multiselect(key="tx_f_pay_0").select("Cash").run()
    assert rows(at) == 1
    at.multiselect(key="tx_f_pay_0").unselect("Cash").run()
    at.text_input(key="tx_f_min_0").input("150").run()
    assert rows(at) == 2                                           # ₹180 and ₹220, not ₹90
    at.text_input(key="tx_f_max_0").input("2,00").run()            # a comma in the wrong place still reads as 200
    assert rows(at) == 1


def test_amounts_the_wrong_way_round_still_work():
    seed()
    at = run_app()
    at.button_group(key="tx_range_sel").set_value("All").run()
    at.text_input(key="tx_f_min_0").input("500").run()
    at.text_input(key="tx_f_max_0").input("100").run()
    assert rows(at) == 3                                           # ₹180, ₹450 and ₹220


def test_an_amount_that_isnt_one_says_so_and_is_ignored():
    seed()
    at = run_app()
    at.button_group(key="tx_range_sel").set_value("All").run()
    at.text_input(key="tx_f_min_0").input("lots").run()
    assert not at.exception
    assert rows(at) == 6
    assert "Type an amount" in page_text(at)


def test_a_date_range_looks_beyond_this_month():
    seed()
    at = run_app()
    forty = TODAY - timedelta(days=45)
    at.date_input(key="tx_f_dates_0").set_value((forty, TODAY - timedelta(days=35))).run()
    assert not at.exception
    assert at.button_group(key="tx_range_sel").value == "All"
    assert rows(at) == 1 and "Myntra kurta" in page_text(at)


def test_picking_a_period_drops_the_date_range():
    seed()
    at = run_app()
    at.date_input(key="tx_f_dates_0").set_value((TODAY - timedelta(days=45), TODAY - timedelta(days=35))).run()
    at.button_group(key="tx_range_sel").set_value("This week").run()
    assert not at.exception
    assert at.session_state["tx_dk"] == 1                          # a fresh, empty date field
    assert at.date_input(key="tx_f_dates_1").value == ()
    assert rows(at) == len(ui.match_expenses(db.list_expenses(ME["id"]),
                                              start=TODAY - timedelta(days=TODAY.weekday()), end=TODAY))


def test_clear_filters_empties_everything():
    seed()
    at = run_app()
    at.button_group(key="tx_range_sel").set_value("All").run()
    at.text_input(key="tx_q").input("coffee").run()
    at.multiselect(key="tx_f_cat_0").select("Food & Drinks").run()
    at.button(key="tx_f_clear").click().run()
    assert not at.exception
    assert at.text_input(key="tx_q").value == ""
    assert at.multiselect(key="tx_f_cat_1").value == []
    assert rows(at) == 6
    assert at.button(key="tx_f_clear").disabled


# ------------------------------------------------------------------ pages

def _many(n):
    with db.connect() as con:
        for i in range(n):
            values = db.validate_expense(100 + i, "Food & Drinks", f"Snack {i}", TODAY, "UPI", TODAY)
            con.execute("INSERT INTO expenses (user_id, amount_paise, category, description, date, payment_method,"
                        " created_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (ME["id"], *values, db._now()))


def test_a_long_list_arrives_fifty_at_a_time():
    _many(120)
    at = run_app()
    assert rows(at) == 50
    assert "120 expenses" in summary(at)                          # the total still counts every one
    assert at.button(key="tx_more").label == "Show 50 more"
    at.button(key="tx_more").click().run()
    assert rows(at) == 100
    assert at.button(key="tx_more").label == "Show 20 more"
    at.button(key="tx_more").click().run()
    assert rows(at) == 120
    assert not [b for b in at.button if b.key == "tx_more"]


def test_a_new_search_starts_from_the_top_again():
    _many(120)
    at = run_app()
    at.button(key="tx_more").click().run()
    assert rows(at) == 100
    at.text_input(key="tx_q").input("snack").run()
    assert rows(at) == 50


def test_the_list_shows_the_newest_first_across_pages():
    _many(60)
    at = run_app()
    text = page_text(at)
    assert "Snack 59" in text and "Snack 9<" not in text           # the 50 newest, the oldest ten wait
    df = db.list_expenses(ME["id"])
    assert isinstance(df, pd.DataFrame) and len(df) == 60
