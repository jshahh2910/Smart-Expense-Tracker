"""Data-correctness tests: the numbers people see (IMPROVEMENTS.md 1.1–1.12).

Each test runs against its own temporary database. Pages that depend on "today"
run with a fixed clock (13 Dec 2026, noon) so results don't depend on when the
suite runs.
"""

from __future__ import annotations

import csv
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import auth  # noqa: E402
import categorize  # noqa: E402
import clock  # noqa: E402
import db  # noqa: E402
import findings  # noqa: E402
import predictor  # noqa: E402
import ui  # noqa: E402

TODAY = pd.Timestamp("2026-12-13")
HEADER = ["amount", "category", "description", "date", "payment method"]
ME: dict = {}


@pytest.fixture(autouse=True)
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LEDGER_DB", str(tmp_path / "ledger.db"))
    ME["id"] = db.create_user("asha@example.com", "Asha Rao", auth.hash_password("correct horse battery"))
    db.mark_csv_offer_done(ME["id"])
    ME["token"] = auth.issue_session(ME["id"])
    return tmp_path


@pytest.fixture
def fixed_clock(monkeypatch):
    monkeypatch.setattr(clock, "now", lambda: TODAY + pd.Timedelta(hours=12))


def csv_file(folder: Path, rows: list[list], name="old.csv") -> Path:
    path = folder / name
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(rows)
    return path


def add(amount, category, when, desc="", pay="UPI") -> int:
    return db.add_expense(ME["id"], amount, category, desc, pd.Timestamp(when).date(), pay)


def page(path: str) -> AppTest:
    at = AppTest.from_file(str(ROOT / "overview.py"), default_timeout=30)
    at.session_state["auth_token"] = ME["token"]
    at.run()
    if path != "views/overview.py":
        at.switch_page(path).run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def dialog_app(past: bool = False) -> AppTest:
    """The add dialog kept open on every run (AppTest reruns the whole script)."""
    def script(root, past):
        import sys
        sys.path.insert(0, root)
        import auth
        import ui
        auth.require_user()
        (ui.add_past_dialog if past else ui.add_dialog)()

    at = AppTest.from_function(script, args=(str(ROOT), past), default_timeout=30)
    at.session_state["auth_token"] = ME["token"]
    return at


def html(at: AppTest) -> str:
    return " ".join(m.value for m in at.markdown)


# ------------------------------------------------------------- 1.1 categories

@pytest.mark.parametrize("description, category", [
    ("Uber to office", "Transport"),
    ("Swiggy dinner", "Food & Drinks"),
    ("Netflix", "Entertainment"),
    ("Electricity bill", "Bills & Utilities"),
    ("Blinkit", "Groceries"),
    ("Swiggy Instamart", "Groceries"),            # the longer name wins over "swiggy"
    ("House rent", "Rent & Housing"),
    ("Car EMI", "EMIs & Loans"),
    ("Apollo pharmacy", "Health"),
    ("Gym fees", "Health"),
    ("IndiGo flight to Goa", "Travel"),
    ("Coursera course", "Education"),
    ("Haircut", "Services"),
    ("Netflix subscription", "Entertainment"),
    ("Uber to airport", "Transport"),             # a ride to the airport is getting around, not the trip
    ("Hotel lunch", "Food & Drinks"),             # "hotel" alone often means a restaurant
])
def test_rules_guess_common_merchants(description, category):
    assert categorize.guess(description) == category


def test_unknown_descriptions_are_not_guessed():
    assert categorize.guess("") is None
    assert categorize.guess("xyzzy") is None


def test_the_users_own_history_beats_the_rules():
    history = [("Uber to office", "Services")]       # this person files it differently
    assert categorize.guess("uber to office", history) == "Services"


def test_a_distinctive_word_from_history_is_used():
    history = [("Ramesh darzi shirts", "Shopping")]     # no rule knows "darzi"
    assert categorize.guess("Ramesh darzi", history) == "Shopping"


def test_add_dialog_starts_with_no_category_and_guesses_from_the_description():
    at = dialog_app()
    at.run()
    assert at.selectbox[0].value is None, "no silent default category"
    at.text_input(key="add_desc_0").input("Swiggy dinner").run()
    assert at.selectbox[0].value == "Food & Drinks"
    assert "guessed from the description" in html(at)
    at.selectbox[0].select("Other").run()                   # the person's choice wins
    at.text_input(key="add_desc_0").input("Uber home").run()
    assert at.selectbox[0].value == "Other"


def test_add_dialog_asks_for_a_category_it_cannot_guess():
    at = dialog_app()
    at.run()
    at.text_input(key="add_amount_0").input("50")
    at.text_input(key="add_desc_0").input("xyzzy")
    at.button(key="add_submit").click().run()
    assert "Choose a category" in field_errors(at)
    assert db.list_expenses(ME["id"]).empty


def field_errors(at) -> str:
    return " ".join(m.value for m in at.markdown if 'class="field-error"' in m.value)


def test_add_dialog_shows_every_problem_under_its_own_field():
    at = dialog_app()
    at.run()
    at.text_input(key="add_desc_0").input("xyzzy")          # nothing to guess a category from
    at.button(key="add_submit").click().run()
    errors = field_errors(at)
    for says in ("greater than zero", "Choose a category", "Choose how you paid"):
        assert says in errors, says
    assert not at.error, "nothing left as a box under the buttons"
    assert db.list_expenses(ME["id"]).empty
    at.text_input(key="add_amount_0").input("abc")
    at.button(key="add_submit").click().run()
    assert "as a number" in field_errors(at)


def test_field_errors_say_which_field():
    today = TODAY.date()
    for args, field in (((0, "Other", "", today, "UPI"), "amount"), (("5", "Nope", "", today, "UPI"), "category"),
                        (("5", "Other", "", today, "Gold"), "payment"),
                        (("5", "Other", "", today + timedelta(days=1), "UPI"), "date")):
        with pytest.raises(db.FieldError) as e:
            db.validate_expense(*args, today=today)
        assert e.value.field == field


def test_add_and_start_another_keeps_the_dialog_going():
    at = dialog_app()
    at.run()
    at.text_input(key="add_amount_0").input("40")
    at.text_input(key="add_desc_0").input("Chai")
    at.selectbox[0].select("Food & Drinks")
    at.selectbox[1].select("Cash")
    at.button(key="add_another").click().run()
    assert not at.exception
    assert list(db.list_expenses(ME["id"])["description"]) == ["Chai"]
    assert "Added ₹40 to Food &amp; Drinks" in html(at)
    assert at.text_input(key="add_amount_1").value == "" and at.text_input(key="add_desc_1").value == "", \
        "fresh fields for the next one"
    assert at.selectbox[0].value is None and at.selectbox[1].value == "Cash", "payment method carries over"


# ------------------------------------------------------------ 1.2 daily average

def test_daily_average_counts_calendar_days_not_active_days(fixed_clock):
    add(500, "Other", "2026-11-05")
    add(300, "Other", "2026-12-01")
    add(350, "Other", "2026-12-10")
    text = html(page("views/overview.py"))
    assert f'>{ui.figure_html("₹50")}</div>' in text, "₹650 over the 13 days of December so far"
    assert "Over 13 days of December" in text


def test_daily_average_for_a_new_user_starts_on_their_first_day(fixed_clock):
    # A week or more in (before that Overview leaves the daily average out: one day's average is that day).
    add(405, "Other", "2026-12-05")
    add(405, "Other", "2026-12-12")
    text = html(page("views/overview.py"))
    assert f'>{ui.figure_html("₹90")}</div>' in text, "₹810 over 5–13 Dec (9 days), not over the whole month"
    assert "since you started on 5 Dec" in text


def test_overview_leaves_out_the_daily_average_in_the_first_week(fixed_clock):
    add(300, "Other", "2026-12-10")
    add(300, "Other", "2026-12-12")
    assert "Daily average" not in html(page("views/overview.py"))


def test_overview_and_analytics_give_the_same_daily_average(fixed_clock):
    # A new user's first days: Analytics used to divide by the day of the month (₹600 / 13 = ₹46)
    # while Overview divided by the days since they started (₹600 / 4 = ₹150).
    add(300, "Other", "2026-12-10")
    add(300, "Other", "2026-12-12")
    analytics = html(page("views/analytics.py"))
    assert "<b>₹150</b><span>A day, since 10 Dec</span>" in analytics
    assert "₹46" not in analytics


def test_daily_average_days_follow_one_rule():
    dec, nov = pd.Period("2026-12", "M"), pd.Period("2026-11", "M")
    assert clock.days_counted(dec, pd.Timestamp("2026-12-10"), TODAY) == (4, pd.Timestamp("2026-12-10"))
    assert clock.days_counted(dec, pd.Timestamp("2026-01-05"), TODAY) == (13, pd.Timestamp("2026-12-01"))
    assert clock.days_counted(nov, pd.Timestamp("2026-11-21"), TODAY) == (10, pd.Timestamp("2026-11-21")), \
        "a past month you started in: from your first day to its last"
    assert clock.days_counted(nov, pd.Timestamp("2026-01-05"), TODAY)[0] == 30


def test_one_expense_is_one_expense(fixed_clock):
    add(180, "Food & Drinks", "2025-06-01", "Chai")     # last year, so the All time figure shows
    text = html(page("views/overview.py"))
    assert "1 expense" in text and "expenses" not in text.split("All time")[-1][:200]
    assert "1 transactions" not in text


# ------------------------------------------------------------------ 1.3 paise

def test_amounts_round_half_up_to_paise():
    assert db.to_paise("19.995") == 2000
    assert db.to_paise(0.1 + 0.2) == 30
    assert db.to_paise("1,234.5") == 123450
    with pytest.raises(ValueError):
        db.to_paise("ten")


def test_mistyped_amounts_say_what_is_wrong():
    today = TODAY.date()
    cases = {"25000000": "above ₹1 crore", "-50": "greater than zero", "0": "greater than zero",
             "abc": "as a number", "": "greater than zero"}
    for typed, says in cases.items():
        with pytest.raises(ValueError, match=says):
            db.validate_expense(typed, "Other", "", today, "UPI", today=today)
    assert db.MAX_AMOUNT == 10_000_000, "the message says ₹1 crore"
    assert db.validate_expense("₹ 1,850.50", "Other", "", today, "UPI", today=today)[0] == 185050


def test_totals_are_exact():
    for _ in range(10):
        add(0.1, "Other", "2026-12-01")
    df = db.list_expenses(ME["id"])
    assert df["paise"].sum() == 100
    assert df["paise"].dtype.kind == "i"


def test_migration_converts_rupees_to_paise_without_losing_money(tmp_path, monkeypatch):
    old = tmp_path / "old.db"
    con = sqlite3.connect(old)
    con.executescript(db.SCHEMA)          # the version-1 layout, amounts in REAL rupees
    con.execute("INSERT INTO users (id, email, name, created_at) VALUES (1, 'a@b.c', 'A', '2026-01-01')")
    amounts = [450.0, 0.1, 0.2, 99.99, 1234.56]
    for a in amounts:
        con.execute("INSERT INTO expenses (user_id, amount, category, description, date, payment_method, created_at)"
                    " VALUES (1, ?, 'Other', '', '2026-12-01', 'UPI', '2026-12-01')", (a,))
    con.commit()
    con.close()

    monkeypatch.setenv("LEDGER_DB", str(old))
    df = db.list_expenses(1)
    assert list(df["paise"]) == [45000, 10, 20, 9999, 123456]
    assert df["paise"].sum() == round(sum(amounts) * 100)
    with db.connect() as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION


# ------------------------------------------------------------------ 1.4 clock

def test_today_follows_the_users_timezone(monkeypatch):
    monkeypatch.setattr(clock, "tz_name", lambda: "Pacific/Kiritimati")    # UTC+14
    ahead = clock.today_date()
    monkeypatch.setattr(clock, "tz_name", lambda: "Pacific/Pago_Pago")     # UTC−11
    behind = clock.today_date()
    # UTC+14 and UTC-11 are 25 hours apart: one day apart, or two during 10:00-11:00 UTC.
    assert timedelta(days=1) <= ahead - behind <= timedelta(days=2)


def test_unknown_timezones_fall_back_to_the_default():
    assert clock.tz_name() == clock.DEFAULT_TZ


def test_future_is_measured_against_the_users_today():
    today = date(2026, 12, 13)
    db.validate_expense(10, "Other", "", today, "UPI", today=today)
    with pytest.raises(ValueError, match="future"):
        db.validate_expense(10, "Other", "", today + timedelta(days=1), "UPI", today=today)


# ------------------------------------------------------------- 1.5 formatting

def test_indian_grouping():
    assert ui.money(1234567, indian=True) == "₹12,34,567"
    assert ui.money(123, indian=True) == "₹123"
    assert ui.money(-123456.5, 2, indian=True) == "-₹1,23,456.50"


def test_international_grouping():
    assert ui.money(1234567, indian=False) == "₹1,234,567"


def test_short_labels_follow_the_locale():
    assert ui.short_money(150000, indian=True) == "₹1.5L"
    assert ui.short_money(20000000, indian=True) == "₹2Cr"
    assert ui.short_money(1500000, indian=False) == "₹1.5M"
    assert ui.short_money(500, indian=False) == "₹500"


def test_lakh_grouping_whatever_the_browser_language():
    # Many people in India run their browser in English (US); following it showed "₹185,000".
    assert ui.money(185000) == "₹1,85,000"
    assert ui.short_money(150000) == "₹1.5L"


def test_a_real_amount_is_never_shown_as_zero():
    assert ui.money(0.4) == "₹0.40", "whole rupees by default, but never ₹0 for a real amount"
    assert ui.money(-0.4) == "-₹0.40"
    assert ui.money(0) == "₹0"
    assert ui.money(149.5) == "₹150", "estimates and averages stay in whole rupees"
    assert ui.money(149.5, None) == "₹149.50" and ui.money(149, None) == "₹149"


def test_summaries_of_real_amounts_keep_the_paise(fixed_clock):
    add(149.50, "Food & Drinks", "2026-12-10", "Lunch")
    assert "₹149.50" in html(page("views/overview.py"))
    assert "₹149.50" in html(page("views/analytics.py"))


def test_quiet_since_waits_two_weeks():
    last = pd.Timestamp("2026-05-31")
    assert clock.quiet_since(last, TODAY) == last
    assert clock.quiet_since(TODAY - pd.Timedelta(days=13), TODAY) is None
    assert clock.quiet_since(TODAY - pd.Timedelta(days=14), TODAY) == TODAY - pd.Timedelta(days=14)
    assert clock.quiet_since(None, TODAY) is None and clock.quiet_since(pd.NaT, TODAY) is None
    assert clock.short_date(last, TODAY) == "31 May"
    assert clock.short_date(pd.Timestamp("2025-05-31"), TODAY) == "31 May 2025"


@pytest.mark.parametrize("path", ["views/forecast.py", "views/insights.py"])
def test_a_user_who_stopped_logging_is_told_so_not_compared(fixed_clock, path):
    for i, day in enumerate(pd.date_range("2026-04-01", "2026-05-31")):
        add(200 + (i % 5) * 40, ["Food & Drinks", "Transport", "Shopping"][i % 3], str(day.date()))
    text = html(page(path))
    assert "You haven't logged anything since <b>31 May</b>" in text
    for comparison in ("under a usual", "over a usual", "is down", "is up", "less than usual"):
        assert comparison not in text, f"compared an empty month with usual: {comparison!r}"


# ------------------------------------------------------ 1.6 / 1.7 / 1.9 analytics

def _analytics_data():
    add(1000, "Other", "2026-09-15")
    add(2000, "Shopping", "2026-10-15")
    add(300, "Other", "2026-12-05")
    add(100, "Other", "2026-12-06")


def test_analytics_periods_are_calendar_months_ending_today(fixed_clock):
    _analytics_data()
    at = page("views/analytics.py")
    at.button_group(key="an_period").set_value("3 months").run()
    text = html(at)
    assert "1 Oct" in text and "13 Dec 2026" in text
    assert "₹2,400" in text, "October and December only; September is outside the period"


def test_this_month_period(fixed_clock):
    _analytics_data()
    at = page("views/analytics.py")
    at.button_group(key="an_period").set_value("This month").run()
    text = html(at)
    assert "1 Dec" in text and "₹400" in text


def test_typical_expense_is_the_median(fixed_clock):
    _analytics_data()
    text = html(page("views/analytics.py"))
    assert "Typical expense" in text
    assert "₹650" in text, "median of 100, 300, 1000, 2000"
    assert "Average ₹850" in text


# ------------------------------------------------------------------ 1.8 gaps

def test_unlogged_months_do_not_count_as_history(fixed_clock):
    add(500, "Other", "2026-09-10")
    for day in range(2, 9):                              # a week of December: enough days to go on
        add(400, "Other", f"2026-12-{day:02d}")
    o = predictor.month_outlook(db.list_expenses(ME["id"]), TODAY)
    assert o["stage"] == "pace", "October and November weren't logged, so there's only one full month"
    assert "more full month" in html(page("views/forecast.py"))


def _frame(rows):
    return pd.DataFrame([{"amount": float(a), "category": c, "description": d, "date": pd.Timestamp(w)} for a, c, d, w in rows])


def test_no_one_offs_means_no_one_off_figure(fixed_clock):
    # Summed in two orders, these paise amounts used to differ by 2e-13, which showed "+ ₹0 One-offs:".
    for day in pd.date_range("2026-11-30", TODAY):
        for amount in (0.1, 0.2, 0.7, 19.99, 45.35, 0.3):
            add(amount, "Other", day.date())
    o = predictor.month_outlook(db.list_expenses(ME["id"]), TODAY)
    assert o["stage"] == "pace" and o["one_offs"].empty
    assert o["spent"] - o["spent_regular"] == 0
    text = html(page("views/forecast.py"))
    assert "One-offs:" not in text and "+ ₹0" not in text and "Spent so far, regular" not in text


def test_no_forecast_before_two_weeks_of_logging():
    o = predictor.month_outlook(_frame([(5500, "Other", "", "2026-12-10")]), TODAY)
    assert o["stage"] == "learning" and o["days_to_go"] == 10


def test_pace_counts_the_days_before_this_month_too():
    # Early in a month, "your pace" isn't a few days of it: it's the last four weeks, or since you started.
    rows = [(100, "Other", "", f"2026-11-{d:02d}") for d in range(20, 31)] + [(130, "Other", "", "2026-12-05")]
    o = predictor.month_outlook(_frame(rows), TODAY)
    assert o["stage"] == "pace"                       # November started on the 20th: partial, not history
    assert o["pace_since"] == pd.Timestamp("2026-11-20")
    assert o["daily"] == pytest.approx(1230 / 24), "₹1,230 over the 24 days since 20 Nov"
    assert o["end"]["mid"] == pytest.approx(130 + 1230 / 24 * 18)
    assert o["basis"] == {"expenses": 12, "since": pd.Timestamp("2026-11-20")}


def test_pace_looks_back_four_weeks_and_no_further():
    rows = [(1000, "Other", "", f"2026-11-{d:02d}") for d in range(10, 16)]            # before the four weeks
    rows += [(100, "Other", "", day) for day in pd.date_range("2026-11-16", TODAY)]    # the last 28 days
    o = predictor.month_outlook(_frame(rows), TODAY)
    assert o["stage"] == "pace" and o["daily"] == pytest.approx(100)


def test_two_expenses_weeks_apart_are_not_two_weeks_of_spending():
    r = predictor.readiness(_frame([(900, "Other", "", "2026-11-01"), (50, "Other", "", TODAY)]), TODAY)
    assert r["span"] == 43 and r["active"] == 2 and not r["ready"]
    assert r["days_to_go"] == 5, "five more days with expenses, logging one a day from tomorrow"
    o = predictor.month_outlook(_frame([(900, "Other", "", "2026-11-01"), (50, "Other", "", TODAY)]), TODAY)
    assert o["stage"] == "learning"


def test_spending_added_from_before_you_started_counts_at_once():
    # All typed in today, but dated over the last two weeks: that's two weeks of spending.
    days = ["2026-11-29", "2026-12-01", "2026-12-03", "2026-12-05", "2026-12-07", "2026-12-09", "2026-12-11"]
    r = predictor.readiness(_frame([(200, "Food & Drinks", "", d) for d in days]), TODAY)
    assert r["ready"] and r["span"] == 15 and r["active"] == 7 and r["days_to_go"] == 0
    assert findings.readiness is predictor.readiness, "Insights goes by the same rule"


def test_forecast_says_when_it_will_be_ready_and_offers_past_expenses(fixed_clock):
    add(500, "Food & Drinks", "2026-12-10", "Lunch")
    at = page("views/forecast.py")
    text = html(at)
    assert "Keep logging and it's ready on <b>Wed 23 Dec</b>" in text
    assert "add what you spent before you started" in text
    assert "1 day with expenses since 10 Dec" in text and "all of it on Food &amp; Drinks" in text
    assert at.button(key="fc_wait_past").label == "Add past expenses"


def test_forecast_says_what_it_is_based_on(fixed_clock):
    for day in pd.date_range("2026-11-30", TODAY):     # two weeks, to the day
        add(100, "Other", day.date())
    text = html(page("views/forecast.py"))
    assert "At your pace since 30 Nov" in text and "A day, since 30 Nov" in text
    assert "Based on 14 expenses since 30 Nov." in text


def test_adding_past_expenses_starts_yesterday_and_keeps_going(fixed_clock):
    at = dialog_app(past=True)
    at.run()
    when = at.date_input(key="add_date_0").value
    assert when == date(2026, 12, 12), "yesterday"
    assert "Start with yesterday and work back" in html(at)
    assert at.button(key="add_another").proto.type == "primary", "carrying on is the main action"
    at.text_input(key="add_amount_0").input("120")
    at.text_input(key="add_desc_0").input("Auto")
    at.selectbox[0].select("Transport")
    at.selectbox[1].select("Cash")
    at.button(key="add_another").click().run()
    assert not at.exception
    assert "Added ₹120 to Transport on 12 Dec. Next one:" in html(at)
    assert at.date_input(key="add_date_1").value == when, "the date stays for the next one"
    assert "For a forecast:" in html(at)


def test_a_late_first_month_is_left_out_of_the_usual():
    rows = [(50, "Other", "", "2026-08-28")]
    rows += [(1000, "Other", "", f"2026-{m:02d}-10") for m in (9, 10, 11)]
    assert predictor.complete_months(_frame(rows), TODAY) == [pd.Period(f"2026-{m:02d}", "M") for m in (9, 10, 11)]


def test_usual_range_and_one_offs():
    rows = []
    for m, amt in ((9, 900), (10, 1000), (11, 1100)):
        rows += [(amt / 2, "Food & Drinks", "", f"2026-{m:02d}-05"), (amt / 2, "Food & Drinks", "", f"2026-{m:02d}-20")]
    rows += [(500, "Food & Drinks", "", "2026-12-05"), (90000, "Shopping", "Laptop", "2026-12-10")]
    o = predictor.month_outlook(_frame(rows), TODAY)
    assert o["stage"] == "usual"
    assert len(o["one_offs"]) == 1 and o["spent_regular"] == 500
    assert o["usual_now"] == pytest.approx(500)       # by the 13th, a usual month has spent its first half
    assert o["end"]["mid"] == pytest.approx(90500 + 500)
    assert o["end"]["low"] < o["end"]["mid"] < o["end"]["high"]
    assert o["next"]["mid"] == pytest.approx(1000), "the laptop doesn't make next month look expensive"


def test_each_category_gets_its_own_forecast():
    rows = []
    for m, food, cab in ((9, 900, 300), (10, 1000, 400), (11, 1100, 500)):
        rows += [(food / 2, "Food & Drinks", "", f"2026-{m:02d}-05"), (food / 2, "Food & Drinks", "", f"2026-{m:02d}-20"),
                 (cab, "Transport", "", f"2026-{m:02d}-25")]
    rows += [(700, "Food & Drinks", "", "2026-12-05"), (90000, "Shopping", "Laptop", "2026-12-10")]
    o = predictor.month_outlook(_frame(rows), TODAY)
    cats = {c["category"]: c for c in o["categories"]}
    food, cab = cats["Food & Drinks"], cats["Transport"]
    assert food["end"]["mid"] == pytest.approx(700 + 500), "spent so far plus the usual second half"
    assert cab["now"] == 0 and cab["end"]["mid"] == pytest.approx(400), "a category not spent yet still has its usual to come"
    assert food["next"]["mid"] == pytest.approx(1000) and cab["next"]["mid"] == pytest.approx(400)
    assert cab["next"]["low"] < cab["next"]["mid"] < cab["next"]["high"]
    assert "Shopping" not in cats, "a one-off doesn't become a category forecast"


@pytest.mark.parametrize("history", [(9, 10, 11), ()], ids=["usual", "pace"])
def test_the_last_day_of_the_month_has_nothing_left_to_forecast(monkeypatch, history):
    monkeypatch.setattr(clock, "now", lambda: pd.Timestamp("2026-12-31 12:00"))
    for m in history:
        add(800, "Food & Drinks", f"2026-{m:02d}-05")
        add(800, "Food & Drinks", f"2026-{m:02d}-20")
    for d in range(1, 32, 3):
        add(150, "Food & Drinks", f"2026-12-{d:02d}")
    o = predictor.month_outlook(db.list_expenses(ME["id"]), pd.Timestamp("2026-12-31"))
    assert o["stage"] == ("usual" if history else "pace") and o["days_left"] == 0
    text = html(page("views/forecast.py"))
    assert "last day of December" in text
    for stale in ("to go", "Likely by", "heading for", "</i>Likely from here", "likely ₹"):
        assert stale not in text, stale
    if history:
        assert "A usual month" in text
    else:
        assert "where your pace leads" not in text


# ------------------------------------------------------------ 1.10 soft delete

def test_undo_brings_back_the_same_expense():
    eid = add(250, "Transport", "2026-12-01", "Cab")
    assert db.delete_expense(ME["id"], eid)
    assert db.list_expenses(ME["id"]).empty
    assert db.get_expense(ME["id"], eid) is None
    assert db.restore_expense(ME["id"], eid)
    df = db.list_expenses(ME["id"])
    assert list(df["id"]) == [eid] and df.iloc[0]["amount"] == 250


def test_deleted_expenses_cannot_be_edited_or_restored_twice():
    eid = add(250, "Transport", "2026-12-01")
    db.delete_expense(ME["id"], eid)
    assert not db.update_expense(ME["id"], eid, 300, "Transport", "", date(2026, 12, 1), "UPI")
    assert db.restore_expense(ME["id"], eid)
    assert not db.restore_expense(ME["id"], eid)


def test_someone_else_cannot_restore_my_expense():
    eid = add(250, "Transport", "2026-12-01")
    db.delete_expense(ME["id"], eid)
    other = db.create_user("ravi@example.com", "Ravi", auth.hash_password("another long password"))
    assert not db.restore_expense(other, eid)


def test_deleted_expenses_are_purged_after_the_undo_window(tmp_path, monkeypatch):
    keep = add(100, "Other", "2026-12-01")
    old = add(200, "Other", "2026-12-01")
    db.delete_expense(ME["id"], keep)
    with db.connect() as con:
        con.execute("UPDATE expenses SET deleted_at = '2000-01-01T00:00:00+00:00' WHERE id = ?", (old,))
    db._ready.discard(str(db.db_path()))          # as if the app restarted
    with db.connect() as con:
        ids = {r[0] for r in con.execute("SELECT id FROM expenses")}
    assert ids == {keep}, "recently deleted kept for Undo; long-deleted purged"


# ------------------------------------------------------------- 1.11 / 1.12 import

def test_preview_writes_nothing_and_explains_every_skipped_row(workdir):
    path = csv_file(workdir, [
        [120, "Transport", "Uber", "05/11/2026", "UPI"],
        [80, "Snacks", "Swiggy order", "06/11/2026", "GPay"],
        ["abc", "Other", "", "07/11/2026", "Cash"],
        [50, "Other", "", "31/02/2026", "Cash"],
        [50, "Other", "", "08/11/2026", "Bitcoin"],
        [50, "Other"],
    ])
    report = db.read_csv_import(ME["id"], path)
    assert db.list_expenses(ME["id"]).empty, "preview never writes"
    assert len(report.ready) == 2 and report.guessed == 1
    assert report.ready[1]["values"][1] == "Food & Drinks", "unknown category guessed, not dropped"
    rows = dict(report.skipped)
    assert set(rows) == {4, 5, 6, 7}
    assert "isn't a real date" in rows[5]
    assert "Bitcoin" in rows[6]
    assert "fewer than 5 columns" in rows[7]


def test_month_first_dates_are_detected_from_the_whole_file(workdir):
    path = csv_file(workdir, [[10, "Other", "", "11/25/2026", "UPI"], [10, "Other", "", "03/04/2026", "UPI"]])
    report = db.read_csv_import(ME["id"], path)
    assert report.date_order == "month/day/year" and not report.date_order_assumed
    assert report.ready[1]["values"][3] == "2026-03-04"


def test_ambiguous_dates_default_to_day_first_and_say_so(workdir):
    path = csv_file(workdir, [[10, "Other", "", "03/04/2026", "UPI"]])
    report = db.read_csv_import(ME["id"], path)
    assert report.date_order == "day/month/year" and report.date_order_assumed
    assert report.ready[0]["values"][3] == "2026-04-03"


def test_importing_the_same_file_twice_adds_nothing_the_second_time(workdir):
    path = csv_file(workdir, [
        [120, "Transport", "Uber", "05/11/2026", "UPI"],
        [40, "Food", "Chai", "06/11/2026", "Cash"],
        [40, "Food", "Chai", "06/11/2026", "Cash"],      # two genuine chais that day
    ])
    first = db.import_csv(ME["id"], path)
    assert first.added == 3
    second = db.import_csv(ME["id"], path)
    assert second.added == 0 and second.duplicates == 3
    assert len(db.list_expenses(ME["id"])) == 3


def test_import_is_all_or_nothing(workdir, monkeypatch):
    path = csv_file(workdir, [[120, "Transport", "Uber", "05/11/2026", "UPI"],
                              [40, "Food", "Chai", "06/11/2026", "Cash"]])
    real = db.read_csv_import

    def broken(user_id, p):
        report = real(user_id, p)
        bad = dict(report.ready[1])
        bad["values"] = (0, *bad["values"][1:])        # violates the amount > 0 constraint mid-import
        report.ready[1] = bad
        return report

    monkeypatch.setattr(db, "read_csv_import", broken)
    with pytest.raises(sqlite3.IntegrityError):
        db.import_csv(ME["id"], path)
    assert db.list_expenses(ME["id"]).empty, "the first row must not land on its own"


def test_import_dialog_previews_then_imports(workdir):
    path = csv_file(workdir, [[120, "Transport", "Uber", "05/11/2026", "UPI"],
                              [80, "Snacks", "Swiggy order", "06/11/2026", "GPay"],
                              [50, "Other", "", "08/11/2026", "Bitcoin"]], name="expenses.csv")

    def script(root, p):
        import sys
        sys.path.insert(0, root)
        import auth
        import ui
        auth.require_user()
        ui.import_dialog(p)

    at = AppTest.from_function(script, args=(str(ROOT), str(path)), default_timeout=30)
    at.session_state["auth_token"] = ME["token"]
    at.run()
    text = html(at)
    assert "2 expenses</b> ready to import" in text
    assert "1 had a category Ledger doesn't use" in text
    assert "Row 4:" in text and "Bitcoin" in text
    assert db.list_expenses(ME["id"]).empty, "nothing lands before confirming"
    at.button(key="imp_confirm").click().run()
    assert len(db.list_expenses(ME["id"])) == 2
    assert at.session_state["toast"] == "Imported 2 expenses. Skipped 1 that couldn't be read"


def test_overview_offers_a_review_not_a_blind_import(workdir):
    csv_file(workdir, [[120, "Transport", "Uber", "05/11/2026", "UPI"]], name="expenses.csv")
    with db.connect() as con:
        con.execute("UPDATE users SET csv_offer_done = 0 WHERE id = ?", (ME["id"],))
    at = page("views/overview.py")
    assert at.button(key="csv_import").label == "Review"
    assert db.list_expenses(ME["id"]).empty


def test_small_shares_never_read_as_zero_percent():
    assert ui.share(340, 128629) == "<1%"
    assert ui.share(127400, 127500) == ">99%"
    assert ui.share(50, 100) == "50%"
    assert ui.share(0, 100) == "0%"
    assert ui.share(5, 0) == "0%"


def test_analytics_never_shows_months_before_you_started(fixed_clock):
    add(250, "Food & Drinks", "2026-12-10", "Lunch")
    add(250, "Food & Drinks", "2026-12-12", "Lunch")
    text = html(page("views/analytics.py"))
    assert "10 Dec – 13 Dec 2026, since you started" in text, "says why it's shorter than the 6 months picked"
    assert "nothing logged" not in text and "July" not in text


def test_analytics_on_your_first_day_shows_one_date(fixed_clock):
    add(180, "Food & Drinks", "2026-12-13", "Chai")
    text = html(page("views/analytics.py"))
    assert "13 Dec 2026, since you started" in text
    assert "13 Dec – 13 Dec" not in text



def test_a_month_s_categories_open_in_place_with_their_expenses_already_there(fixed_clock):
    add(180, "Food & Drinks", "2026-12-02", "Chai")
    add(420, "Food & Drinks", "2026-12-09", "Groceries")
    add(250, "Transport", "2026-12-05", "Metro top-up")
    at = page("views/analytics.py")                         # one month: it opens straight into it
    text = html(at)
    assert text.count('class="md-cat ') == 2
    assert text.count('class="de-wrap"') == 2, "every category carries its expenses, folded away"
    assert "Groceries" in text and "Metro top-up" in text
    assert "md-cat open" not in text and "md-cat dim" not in text
    lines = [m.value for m in at.markdown if 'class="md-cat' in m.value]
    assert all("meter-row cat-line chev" in v for v in lines), "every line on the same grid"

    at.button(key="mdbtn_2026-12_food_drinks").click().run()
    text = html(at)
    assert text.count("md-cat open") == 1 and text.count("md-cat dim") == 1
    assert "Food &amp; Drinks again to close it" in text, "the hint names the open category"
    at.button(key="mdbtn_2026-12_food_drinks").click().run()
    assert "md-cat open" not in html(at)


# ------------------------------------------------------------ 3.x insights

def _page_text(at) -> str:
    return " ".join(m.value for m in at.markdown)


def test_one_sunday_is_not_a_pattern():
    rows = [(2000, "Shopping", "", "2026-12-06")] + [(100, "Food & Drinks", "", f"2026-12-{d:02d}") for d in (1, 2, 3, 8, 9)]
    assert findings.weekday_pattern(_frame(rows), TODAY) is None


def test_weekdays_are_averaged_not_summed():
    # Five Saturdays at ₹300 against four Fridays at ₹360: summed, Saturday wins; per Saturday, Friday does.
    rows, day = [], pd.Timestamp("2026-08-01")          # a Saturday
    while day <= TODAY:
        if day.dayofweek == 5 and day.month == 8:
            rows.append((300, "Food & Drinks", "", day))
        elif day.dayofweek == 4:
            rows.append((360, "Food & Drinks", "", day))
        elif day.dayofweek == 5:
            rows.append((300, "Food & Drinks", "", day))
        else:
            rows.append((50, "Transport", "", day))
        day += pd.Timedelta(days=1)
    w = findings.weekday_pattern(_frame(rows), TODAY)
    assert w and w["weekday"] == "Friday" and w["avg"] == pytest.approx(360)


def test_changes_wait_for_two_complete_months():
    rows = [(500, "Food & Drinks", "", f"2026-11-{d:02d}") for d in (2, 9, 16, 23)]
    rows += [(500, "Food & Drinks", "", "2026-12-02")]
    assert findings.changes(_frame(rows), TODAY) == {"needed": 1}


def test_changes_name_good_news_and_what_drove_the_rise():
    rows = []
    for m in (9, 10, 11):
        rows += [(1000, "Transport", "Metro", f"2026-{m:02d}-03"), (3000, "Food & Drinks", "Groceries", f"2026-{m:02d}-05")]
    rows += [(1000, "Transport", "Metro", "2026-12-03"), (2500, "Transport", "Uber", "2026-12-08"),
             (500, "Food & Drinks", "Groceries", "2026-12-05")]
    ch = findings.changes(_frame(rows), TODAY)
    cats = {c["category"]: c for c in ch["categories"]}
    assert ch["so_far"] and cats["Transport"]["gap"] == 2500 and cats["Transport"]["mostly"]["name"] == "Uber"
    assert cats["Food & Drinks"]["gap"] == -2500, "spending less is said too, not only more"


def test_early_in_the_month_last_month_is_compared():
    rows = [(1000, "Transport", "", f"2026-{m:02d}-03") for m in (8, 9, 10, 11)] + [(5000, "Transport", "", "2026-11-20")]
    ch = findings.changes(_frame(rows), pd.Timestamp("2026-12-04"))
    assert not ch["so_far"] and str(ch["period"]) == "2026-11" and ch["total"]["gap"] == 5000


def test_unusual_expense_and_regular_costs():
    rows = [(200, "Food & Drinks", "Lunch", f"2026-{m:02d}-{d:02d}") for m in (9, 10, 11) for d in (4, 12, 20)]
    rows += [(649, "Services", "Netflix", f"2026-{m:02d}-05") for m in (9, 10, 11, 12)]
    rows += [(1800, "Food & Drinks", "Anniversary dinner", "2026-12-11")]
    df = _frame(rows)
    unusual = findings.unusual(df, TODAY)
    assert [u["name"] for u in unusual] == ["Anniversary dinner"] and unusual[0]["times"] == pytest.approx(9)
    regular = findings.regular_costs(df, TODAY)
    assert [r["name"] for r in regular] == ["Netflix"] and regular[0]["amount"] == 649


def test_most_frequent_category_is_only_said_when_it_adds_something():
    rows = [(150, "Food & Drinks", "Chai", f"2026-11-{d:02d}") for d in range(1, 13)]
    rows += [(2000, "Shopping", "Shoes", "2026-11-20"), (1500, "Shopping", "Shirt", "2026-11-22")]
    assert findings.small_and_often(_frame(rows), TODAY)["category"] == "Food & Drinks"
    rows = [(150, "Food & Drinks", "Chai", f"2026-11-{d:02d}") for d in range(1, 13)]
    assert findings.small_and_often(_frame(rows), TODAY) is None, "same as the biggest category: said once"


def test_insights_page_no_canned_advice_and_keeps_your_text(fixed_clock):
    for m in (9, 10, 11):
        for d in (3, 10, 17, 24):
            add(400, "Food & Drinks", f"2026-{m:02d}-{d:02d}", "chai at IIT gate")
    add(300, "Food & Drinks", "2026-12-10", "chai at IIT gate")
    text = _page_text(page("views/insights.py"))
    for canned in ("budget", "Plan a few meals", "Wait a day", "travel pass"):
        assert canned not in text
    assert "What's changed" in text and "Chai At Iit Gate" not in text


def test_insights_waits_for_two_weeks(fixed_clock):
    add(500, "Food & Drinks", "2026-12-10", "Lunch")
    text = _page_text(page("views/insights.py"))
    assert "Keep logging and it's ready on" in text and "What's changed" not in text


def test_calendar_day_numbers_are_readable_on_every_shade_of_every_category():
    # Each day's number gets its own ink, worked out from the shade the CSS gives that day.
    for theme, t in ui.THEMES.items():
        empty = ui._mix(ui._rgb(t["alt"]), ui._rgb(t["ink"]), 0.05)
        colours = [s[theme] for s in ui.CATEGORY_STYLE.values()] + [t["accent"]]
        for colour in colours:
            for step in range(1, 21):
                level = step / 20
                bg = ui._mix(empty, ui._rgb(colour), level * 0.85)
                ink = ui._ink_on(bg)
                assert ui._contrast(bg, ui._rgb(ink)) >= 4.5, (theme, colour, level, ink)


# -------------------------------------------------------------- the newer categories

def test_every_category_has_its_own_colour_and_a_drawn_icon():
    assert len(db.CATEGORIES) == 13 and db.CATEGORIES[-1] == "Other"
    assert set(ui.CATEGORY_STYLE) == set(db.CATEGORIES)
    for theme in ("light", "dark"):
        colours = [ui.CATEGORY_STYLE[c][theme] for c in db.CATEGORIES]
        assert len(set(colours)) == len(colours), f"two categories share a colour in {theme}"
    assert all(ui.CATEGORY_STYLE[c]["icon"] in ui.ICONS for c in db.CATEGORIES)
    assert set(categorize.RULES) == set(db.CATEGORIES) - {"Other"}, "every category can be guessed"


def test_the_original_six_keep_their_names_so_no_expense_is_refiled_on_its_own():
    original = {"Food & Drinks", "Shopping", "Entertainment", "Transport", "Services", "Other"}
    assert original <= set(db.CATEGORIES)
    assert set(categorize.FOLDS_INTO.values()) <= original
    assert set(categorize.FOLDS_INTO) == set(db.CATEGORIES) - original


def test_a_client_with_only_the_original_six_gets_the_old_home():
    six = ["Food & Drinks", "Shopping", "Entertainment", "Transport", "Services", "Other"]
    assert categorize.fit("Groceries", six) == "Food & Drinks"
    assert categorize.fit("Health", six) == "Services"
    assert categorize.fit("Groceries", db.CATEGORIES) == "Groceries"
    assert categorize.fit(None, six) is None


def test_existing_accounts_are_offered_the_review_and_new_ones_never(tmp_path, monkeypatch):
    old = tmp_path / "v3.db"
    con = sqlite3.connect(old)
    con.executescript(db.SCHEMA)
    for step in db.MIGRATIONS[:2]:
        con.executescript(step)
    con.execute("PRAGMA user_version = 3")
    con.execute("INSERT INTO users (id, email, name, created_at) VALUES (1, 'a@b.c', 'A', '2026-01-01')")
    con.commit()
    con.close()

    monkeypatch.setenv("LEDGER_DB", str(old))
    assert db.get_user(1)["categories_review_done"] == 0, "had the old categories: offered"
    new = db.create_user("new@example.com", "New", auth.hash_password("correct horse battery"))
    assert db.get_user(new)["categories_review_done"] == 1, "has always had the new ones: nothing to review"


def _old_account_with_mixed_expenses() -> dict:
    db.set_categories_review_done(ME["id"], False)
    ids = {
        "blinkit": add(420, "Food & Drinks", "2026-12-02", "Blinkit"),       # → Groceries
        "rent": add(18000, "Services", "2026-12-01", "House rent"),          # → Rent & Housing
        "power": add(1300, "Other", "2026-12-05", "Electricity bill"),       # Other counts too → Bills
        "chai": add(20, "Food & Drinks", "2026-12-03", "Chai"),              # already right
        "milk_shop": add(60, "Shopping", "2026-12-04", "Milk"),              # chosen on purpose: left alone
        "gone": add(500, "Services", "2026-12-06", "Doctor"),
    }
    db.delete_expense(ME["id"], ids["gone"])                                 # deleted: never offered
    return ids


def test_only_expenses_that_had_nowhere_better_to_go_are_suggested():
    ids = _old_account_with_mixed_expenses()
    found = {r["id"]: r["to"] for r in db.recategorize_candidates(ME["id"])}
    assert found == {ids["blinkit"]: "Groceries", ids["rent"]: "Rent & Housing", ids["power"]: "Bills & Utilities"}


def test_moving_checks_the_category_and_the_owner():
    ids = _old_account_with_mixed_expenses()
    other = db.create_user("ravi@example.com", "Ravi", auth.hash_password("correct horse battery"))
    theirs = db.add_expense(other, 99, "Food & Drinks", "Blinkit", date(2026, 12, 2), "UPI")
    assert db.move_to_category(ME["id"], {ids["blinkit"]: "Groceries", theirs: "Groceries"}) == 1
    assert db.get_expense(other, theirs)["category"] == "Food & Drinks", "someone else's expense never moves"
    with pytest.raises(ValueError):
        db.move_to_category(ME["id"], {ids["rent"]: "Bitcoin"})


def test_overview_offers_the_review_and_not_now_means_never_again(fixed_clock):
    _old_account_with_mixed_expenses()
    at = page("views/overview.py")
    assert "<b>3 of your expenses</b> look like they belong in one" in html(at)
    assert at.button(key="cat_review").label == "Review"
    at.button(key="cat_dismiss").click().run()
    assert db.get_user(ME["id"])["categories_review_done"] == 1
    assert not [b for b in at.button if b.key == "cat_review"]


def _recat_app() -> AppTest:
    """The review kept open on every run, with the undo bar under it (see _confirm_app in test_app)."""
    def script(root):
        import sys
        sys.path.insert(0, root)
        import auth
        import ui
        auth.require_user()
        ui.categories_dialog()
        ui.undo_bar()

    at = AppTest.from_function(script, args=(str(ROOT),), default_timeout=30)
    at.session_state["auth_token"] = ME["token"]
    return at


def test_review_moves_only_what_stays_ticked_and_undo_puts_it_back(fixed_clock):
    ids = _old_account_with_mixed_expenses()
    at = _recat_app()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert all(at.checkbox(key=f"recat_{ids[k]}").value for k in ("blinkit", "rent", "power")), "ticked to start"
    assert "now in Food & Drinks" in at.checkbox(key=f"recat_{ids['blinkit']}").label
    at.checkbox(key=f"recat_{ids['power']}").uncheck().run()
    assert at.button(key="recat_move").label == "Move 2 expenses"
    assert db.get_expense(ME["id"], ids["rent"])["category"] == "Services", "nothing moves before Move"

    at.button(key="recat_move").click().run()
    assert db.get_expense(ME["id"], ids["blinkit"])["category"] == "Groceries"
    assert db.get_expense(ME["id"], ids["rent"])["category"] == "Rent & Housing"
    assert db.get_expense(ME["id"], ids["power"])["category"] == "Other", "unticked: left where it was"
    assert db.get_user(ME["id"])["categories_review_done"] == 1
    assert "Moved <b>2 expenses</b> to the new categories" in html(at)

    # Undo in a fresh run, as in test_app's delete test: AppTest keeps the moved expenses' boxes in
    # its tree after the rerun, though they're gone from the page.
    undo = _recat_app()
    undo.session_state["last_moved"] = at.session_state["last_moved"]
    undo.run()
    undo.button(key="undo_move").click().run()
    assert db.get_expense(ME["id"], ids["blinkit"])["category"] == "Food & Drinks"
    assert db.get_expense(ME["id"], ids["rent"])["category"] == "Services"
    assert db.get_user(ME["id"])["categories_review_done"] == 0, "undone: offered again"


def test_keep_them_where_they_are_moves_nothing():
    ids = _old_account_with_mixed_expenses()
    at = _recat_app()
    at.run()
    at.button(key="recat_keep").click().run()
    assert db.get_expense(ME["id"], ids["blinkit"])["category"] == "Food & Drinks"
    assert db.get_user(ME["id"])["categories_review_done"] == 1


def test_a_label_shows_a_description_exactly_as_typed():
    assert ui._plain("50% off *today* [sale]") == "50% off \\*today\\* \\[sale\\]"


def test_importing_understands_the_newer_category_names(workdir):
    path = csv_file(workdir, [[420, "groceries", "", "05/11/2026", "UPI"], [1300, "Bills", "", "06/11/2026", "UPI"],
                              [9000, "EMI", "", "07/11/2026", "UPI"]])
    report = db.read_csv_import(ME["id"], path)
    assert [r["values"][1] for r in report.ready] == ["Groceries", "Bills & Utilities", "EMIs & Loans"]
    assert report.guessed == 0


def test_charts_show_the_biggest_five_and_put_the_rest_together():
    few = pd.Series({"Food & Drinks": 5.0, "Transport": 4.0, "Shopping": 3.0, "Health": 2.0, "Travel": 1.0, "Other": 1.0})
    assert ui.top_categories(few).index.tolist() == few.index.tolist(), "six or fewer: each keeps its colour"
    many = pd.Series({"Food & Drinks": 50.0, "Other": 45.0, "Transport": 40.0, "Shopping": 30.0, "Groceries": 20.0,
                      "Health": 10.0, "Travel": 5.0, "Education": 1.0})
    top = ui.top_categories(many)
    assert top.index.tolist() == ["Food & Drinks", "Transport", "Shopping", "Groceries", "Health", ui.REST]
    assert top[ui.REST] == 51.0, "Other goes in with the rest, so there's one grey, not two"
    assert top.sum() == many.sum()


def _spread_over_categories(month: str = "2026-12", n: int = 8) -> None:
    for i, cat in enumerate([c for c in db.CATEGORIES if c != "Other"][:n]):
        add(1000 - i * 100, cat, f"{month}-{i + 1:02d}")


def test_overview_strip_puts_small_categories_together(fixed_clock):
    _spread_over_categories()
    text = html(page("views/overview.py"))
    assert ui.REST in text and "Rent &amp; Housing" in text
    assert "Travel<b>" not in text, "the eighth category is in Everything else, not its own segment"


def test_month_chart_colours_the_biggest_five_and_opens_the_rest_unfocused(fixed_clock):
    _spread_over_categories("2026-11")
    _spread_over_categories("2026-12")
    df = db.list_expenses(ME["id"])
    months = pd.period_range("2026-11", "2026-12", freq="M")
    fig, trace_cats = ui.month_bars(df, months, set(months), pd.Series(False, index=df.index))
    assert trace_cats == db.CATEGORIES[:5] + [None], "the rest opens the month without a focus"
    assert fig.data[-1].name == ui.REST and sum(fig.data[-1].y) == 2 * (500 + 400 + 300)


def test_one_month_shows_the_category_split_once(fixed_clock):
    add(400, "Food & Drinks", "2026-12-02", "Lunch")
    add(900, "Groceries", "2026-12-05", "Blinkit")
    text = html(page("views/analytics.py"))
    assert text.count(">By category<") == 1, "the month's split, not the same split twice"


def test_this_month_keeps_its_comparison_in_the_one_split(fixed_clock):
    for day in ("2026-11-02", "2026-11-09"):
        add(400, "Food & Drinks", day, "Lunch")
    add(1000, "Food & Drinks", "2026-12-02", "Lunch")
    at = page("views/analytics.py")
    at.session_state["an_period"] = "This month"
    at.run()
    text = html(at)
    assert text.count(">By category<") == 1
    assert "Compared with at this point last month." in text
    assert "25% more" in text, "₹1,000 against ₹800 by the 13th of November"


def test_longer_periods_still_show_the_periods_split_with_its_comparison(fixed_clock):
    for m in (10, 11, 12):
        add(400, "Food & Drinks", f"2026-{m:02d}-02", "Lunch")
    text = html(page("views/analytics.py"))
    assert text.count(">By category<") == 2, "the open month's, then the whole period's"


# ------------------------------------------------------------ first-time-user fixes (QA, 1 Jan 2027)

def test_first_month_rent_and_emis_are_not_one_offs_but_a_laptop_still_is():
    # A first month: no earlier rent to match, which used to make rent and the EMI "one-offs".
    rows = [(200, "Food & Drinks", "Lunch", f"2026-12-{d:02d}") for d in range(1, 11)]
    rows += [(25000, "Rent & Housing", "Rent for December", "2026-12-01"),
             (8400, "EMIs & Loans", "Car loan EMI", "2026-12-05"),
             (25000, "Services", "House rent", "2026-12-02"),          # filed before the new categories
             (50000, "Rent & Housing", "Security deposit", "2026-12-01"),
             (85000, "Shopping", "Laptop", "2026-12-08")]
    df = _frame(rows)
    flagged = set(df.loc[predictor.one_off_mask(df), "description"])
    assert flagged == {"Security deposit", "Laptop"}


def test_one_offs_are_counted_in_the_sentence(fixed_clock):
    assert ui.one_offs_phrase(["Laptop"], 85000) == "Laptop (₹85,000), a one-off"
    assert ui.one_offs_phrase(["Laptop", "Flight home"], 110000) == "Laptop and Flight home (₹1,10,000), both one-offs"
    assert ui.one_offs_phrase(["Laptop", "Flight", "Sofa"], 140000) == "Laptop and 2 more (₹1,40,000), all one-offs"
    for day in pd.date_range("2026-11-30", TODAY):
        add(150, "Food & Drinks", day.date(), "Lunch")
    add(85000, "Shopping", "2026-12-08", "Laptop")
    add(25000, "Travel", "2026-12-10", "Flight home")
    text = html(page("views/forecast.py"))
    assert "both one-offs" in text and "a one-off" not in text and "1 more" not in text


def test_a_metro_card_recharge_is_transport_and_a_phone_recharge_is_a_bill():
    for desc in ("Metro card recharge", "Metro recharge", "metro card", "FASTag recharge"):
        assert categorize.guess(desc) == "Transport", desc
    for desc in ("Jio recharge", "Mobile recharge", "Airtel prepaid recharge"):
        assert categorize.guess(desc) == "Bills & Utilities", desc


def _browser(monkeypatch, cookies: dict) -> None:
    """Pretend the page was opened by a browser sending these cookies (AppTest has no browser)."""
    from types import SimpleNamespace

    import streamlit.runtime.context as context
    monkeypatch.setattr(context, "_get_client_context",
                        lambda: SimpleNamespace(cookies=cookies, headers=[], remote_ip=None))


def test_the_theme_you_picked_survives_a_reload(fixed_clock, monkeypatch):
    _browser(monkeypatch, {})
    at = page("views/overview.py")
    assert at.session_state["theme"] == "light" and "theme_picked" not in at.session_state
    at.button(key="nav_theme").click().run()
    assert at.session_state["theme"] == "dark" and at.session_state["theme_picked"]
    written = " ".join(frame.proto.srcdoc for frame in at.get("iframe"))
    assert "ledger_theme=dark; Path=/; Max-Age=31536000; SameSite=Strict" in written
    # A reload is a new session: the browser sends the cookie back, and the page opens dark.
    _browser(monkeypatch, {"ledger_theme": "dark", auth.COOKIE: ME["token"]})
    again = AppTest.from_file(str(ROOT / "overview.py"), default_timeout=30)
    again.run()
    assert not again.exception and again.session_state["theme"] == "dark"
    # Something that isn't a theme is ignored.
    _browser(monkeypatch, {"ledger_theme": "purple"})
    assert page("views/overview.py").session_state["theme"] == "light"


def test_the_theme_button_has_no_tooltip(fixed_clock):
    at = page("views/overview.py")
    button = at.button(key="nav_theme")
    assert not button.help and button.label == "Switch to dark mode"
