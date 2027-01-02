"""Smoke and behaviour tests for the Smart Expense Tracker.

Run from the project root:  python3 -m pytest -q

Every test runs in a temporary folder with its own database and a signed-in
test account, so your real data is never touched. Streamlit's AppTest runs the
app headlessly.
"""

from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import auth  # noqa: E402
import db  # noqa: E402
import ui  # noqa: E402

PAGES = ["views/overview.py", "views/analytics.py", "views/forecast.py", "views/insights.py"]
SUBMIT = "add_submit"
HEADER = ["amount", "category", "description", "date", "payment method"]


ME: dict = {}   # the signed-in test account: id and session token


def write_csv(folder: Path, rows: list[list]) -> Path:
    """Give the test account these expenses (through the same import the app uses)."""
    path = folder / "seed.csv"
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(rows)
    db.import_csv(ME["id"], path)
    return path


def load() -> pd.DataFrame:
    return ui.load_expenses(ME["id"])


def sample_rows() -> list[list]:
    """A few months of spending ending today, across several categories."""
    today = pd.Timestamp.today().normalize()
    rows = []
    for months_ago, (amt, cat, desc, pay) in enumerate([
        (450, "Transport", "Cab", "UPI"),
        (800, "Entertainment", "Bowling", "Card"),
        (350, "Food", "Dinner", "Cash"),
        (1200, "Shopping", "Shoes", "Card"),
        (706, "Services", "Internet", "UPI"),
    ]):
        day = today - pd.DateOffset(months=months_ago)
        rows.append([amt, cat, desc, day.strftime("%d/%m/%Y"), pay])
        rows.append([amt / 2, "Food & Drinks", "Coffee", day.strftime("%d/%m/%Y"), "UPI"])
    return rows


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LEDGER_DB", str(tmp_path / "ledger.db"))
    ME["id"] = db.create_user("asha@example.com", "Asha Rao", auth.hash_password("correct horse battery"))
    db.mark_csv_offer_done(ME["id"])
    ME["token"] = auth.issue_session(ME["id"])
    return tmp_path


def run_app(page: str | None = None, token: str | None = "me") -> AppTest:
    at = AppTest.from_file(str(ROOT / "overview.py"), default_timeout=30)
    if token:
        at.session_state["auth_token"] = ME["token"] if token == "me" else token
    at.run()
    if page and page != "views/overview.py":
        at.switch_page(page).run()
    return at


def assert_clean(at: AppTest) -> None:
    assert not at.exception, [e.value for e in at.exception]


# ------------------------------------------------------------------ rendering

@pytest.mark.parametrize("page", PAGES)
def test_every_page_renders_with_data(workdir, page):
    write_csv(workdir, sample_rows())
    at = run_app(page)
    assert_clean(at)
    html = " ".join(m.value for m in at.markdown)
    assert "<style>" in html, "design system CSS missing"
    assert 'class="hero' in html, "page headline missing"   # "hero", or "hero has-total" with a figure
    assert 'class="field"' not in html, "the old colour background should be gone"


@pytest.mark.parametrize("page", PAGES)
def test_every_page_renders_without_any_data(workdir, page):
    # A brand-new account with no expenses: pages must show an empty state, not crash.
    at = run_app(page)
    assert_clean(at)


def test_overview_shows_this_months_total(workdir):
    write_csv(workdir, sample_rows())
    df = load()
    month, _ = ui.latest_month(df)
    at = run_app()
    amount = ui.money(month["amount"].sum(), None)
    assert any(f'<p class="total-fig">{ui.figure_html(amount)}</p>' in m.value for m in at.markdown)


@pytest.mark.parametrize("page", PAGES)
def test_each_page_leads_with_one_figure_at_most(workdir, page):
    # A page leads with its one total. Two would mean neither is the total.
    write_csv(workdir, sample_rows())
    at = run_app(page)
    assert_clean(at)
    html = " ".join(m.value for m in at.markdown)
    assert html.count('class="total-fig"') <= 1


@pytest.mark.parametrize("text, expected", [
    ("₹18,460.50", '<span class="cur">₹</span>18,460<span class="paise">.50</span>'),
    ("₹2,97,216", '<span class="cur">₹</span>2,97,216'),
    ("-₹120.40", '-<span class="cur">₹</span>120<span class="paise">.40</span>'),
    ("Rent & Housing", "Rent &amp; Housing"),          # not an amount: only escaped
    ("<b>₹5</b>", "&lt;b&gt;₹5&lt;/b&gt;"),
])
def test_figures_are_set_with_smaller_rupee_sign_and_paise(text, expected):
    assert ui.figure_html(text) == expected


def test_nav_bar_has_add_and_theme_buttons(workdir):
    write_csv(workdir, sample_rows())
    at = run_app()
    assert_clean(at)
    assert at.button(key="nav_add").label == "Add expense"
    assert at.button(key="nav_theme") is not None


# ---------------------------------------------------------------- behaviour

def test_theme_toggle_switches_light_and_dark(workdir):
    write_csv(workdir, sample_rows())
    at = run_app()
    first = at.session_state["theme"]
    at.button(key="nav_theme").click().run()
    assert at.session_state["theme"] == ("dark" if first == "light" else "light")
    assert_clean(at)


def test_add_button_opens_the_dialog(workdir):
    write_csv(workdir, sample_rows())
    at = run_app()
    at.button(key="nav_add").click().run()
    assert_clean(at)
    assert at.button(key=SUBMIT).label == "Add expense"


def _dialog_app() -> AppTest:
    """Render the add dialog on every run. In the browser a dialog reruns on its
    own; AppTest reruns the whole script, so this harness keeps it open."""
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


def test_add_expense_through_dialog(workdir):
    write_csv(workdir, sample_rows())
    before = len(load())
    at = _dialog_app()
    at.run()
    at.text_input(key="add_amount_0").input("123")
    at.text_input(key="add_desc_0").input("Test lunch")
    at.selectbox[0].select("Transport")
    at.button(key=SUBMIT).click().run()
    assert_clean(at)
    after = load()
    assert len(after) == before + 1
    last = after.iloc[-1]
    assert (last["description"], last["amount"], last["category"]) == ("Test lunch", 123.0, "Transport")
    assert at.session_state["toast"] == "Added ₹123 to Transport"


def test_add_expense_rejects_empty_amount(workdir):
    write_csv(workdir, sample_rows())
    before = len(load())
    at = _dialog_app()
    at.run()
    at.button(key=SUBMIT).click().run()
    assert len(load()) == before
    assert any("field-error" in m.value and "greater than zero" in m.value for m in at.markdown), \
        "the problem shows under Amount"
    assert not at.error, "not as a box under the buttons"


def test_analytics_filters_to_one_category(workdir):
    write_csv(workdir, sample_rows())
    at = run_app("views/analytics.py")
    at.button_group(key="an_cats").set_value(["Transport"]).run()
    assert_clean(at)
    html = " ".join(m.value for m in at.markdown)
    assert "Top category" in html and ">Transport<" in html


# ------------------------------------------------------------------- helpers

def test_food_is_merged_into_food_and_drinks(workdir):
    write_csv(workdir, sample_rows())
    assert "Food" not in set(load()["category"])


def test_unlogged_months_are_gaps_not_zero(workdir):
    write_csv(workdir, [[100, "Other", "a", "15/01/2025", "UPI"], [50, "Other", "b", "15/04/2025", "UPI"]])
    s = ui.monthly_totals(load())
    assert s.iloc[0] == 100 and s.iloc[3] == 50
    assert s.iloc[1:3].isna().all(), "months with nothing logged must be gaps, not ₹0"


def test_logged_months_without_matching_expenses_are_zero(workdir):
    write_csv(workdir, [[100, "Transport", "a", "15/01/2025", "UPI"], [70, "Other", "b", "15/02/2025", "UPI"],
                        [50, "Transport", "c", "15/03/2025", "UPI"]])
    df = load()
    s = ui.monthly_totals(df[df["category"] == "Transport"], logged=df)
    assert list(s.values) == [100, 0, 50], "February was logged, so Transport really was ₹0 then"


def test_change_phrase():
    assert ui.change_phrase(None, "last month") == ""
    assert ui.change_phrase(12.4, "last month") == "12% more than last month"
    assert ui.change_phrase(-30, "last month") == "30% less than last month"
    assert ui.change_phrase(0.3, "last month") == "about the same as last month"


def test_money_format():
    assert ui.money(1234567) == "₹12,34,567"
    assert ui.money(12.5, 2) == "₹12.50"
    assert ui.money(12.5, None) == "₹12.50" and ui.money(800, None) == "₹800"


def test_pages_keep_still_on_load_and_respect_reduced_motion(workdir):
    write_csv(workdir, sample_rows())
    at = run_app()
    assert_clean(at)
    css = next(m.value for m in at.markdown if "<style>" in m.value)
    assert "prefers-reduced-motion: reduce" in css, "reduced-motion fallback missing"
    # An app screen is whole the moment it loads: nothing waits, hidden, to be scrolled to.
    assert "fx-rv" not in css and "fx-rv" not in ui._FX_JS, "content must not be hidden until revealed"
    # Motion answers what you do, and settles without overshooting (no bounce curves).
    assert not re.search(r"cubic-bezier\([^)]*,\s*1\.\d", css), "bounce easing"
    # The script turns off its own motion when the visitor asks for reduced motion.
    assert "if (motion) d.documentElement.classList.add('fx')" in ui._FX_JS
    # The script must live in the page, not in Streamlit's replaceable frame, or it stalls after sign-in.
    assert 'type="text/plain" id="fx-src"' in ui._FX_JS and "w.document.head.appendChild(s)" in ui._FX_JS


def test_expense_history_has_no_minus_sign():
    rows = pd.DataFrame({
        "amount": [250.0], "category": ["Transport"], "description": ["Cab"],
        "date": [pd.Timestamp.today().normalize()], "payment_method": ["UPI"], "id": [1],
    })
    html = ui.transaction_list(rows)
    assert ">₹250<" in html
    assert "−" not in html and "-₹" not in html


def _nav_add_wrapper(at: AppTest) -> str:
    """Key of the container around the nav's Add button."""
    def walk(node):
        for child in getattr(node, "children", {}).values():
            block_id = getattr(getattr(child, "proto", None), "id", "") or ""
            if "-navadd_" in block_id:
                return block_id.rsplit("-", 1)[-1]
            found = walk(child)
            if found:
                return found
        return None
    return walk(at.main)


def test_nav_add_waits_on_overview_but_shows_elsewhere(workdir):
    write_csv(workdir, sample_rows())
    at = run_app()
    assert at.button(key="hero_add").label == "Add expense"  # the opening section's own button
    assert _nav_add_wrapper(at) == "navadd_overview"          # hidden until you scroll past it
    for page in PAGES[1:]:
        at = run_app(page)
        assert _nav_add_wrapper(at) == "navadd_other", page   # always visible
    css = next(m.value for m in at.markdown if "<style>" in m.value)
    assert "html.js.before-hero .st-key-navadd_overview" in css   # hidden only by the script, never by default


def _rows_shown(at: AppTest) -> int:
    return sum(m.value.count('<div class="tx">') for m in at.markdown)


def test_activity_switch_filters_by_period(workdir):
    write_csv(workdir, sample_rows())  # 2 expenses today, 10 in total
    at = run_app()
    assert at.button_group(key="tx_range_sel").value == "This month"
    for period, expected in [("Today", 2), ("All", 10)]:
        at.button_group(key="tx_range_sel").set_value(period).run()
        assert_clean(at)
        assert _rows_shown(at) == expected, period
    html = " ".join(m.value for m in at.markdown)
    assert "10 expenses" in html


def test_activity_switch_never_ends_up_empty(workdir):
    write_csv(workdir, sample_rows())
    at = run_app()
    at.button_group(key="tx_range_sel").set_value("Today").run()
    at.button_group(key="tx_range_sel").set_value(None).run()  # clicking the selected period again
    assert at.button_group(key="tx_range_sel").value == "Today"
    assert _rows_shown(at) == 2


def test_empty_period_explains_itself(workdir):
    old = (pd.Timestamp.today() - pd.DateOffset(months=3)).strftime("%d/%m/%Y")
    write_csv(workdir, [[100, "Other", "Old thing", old, "UPI"]])
    at = run_app()
    at.button_group(key="tx_range_sel").set_value("Today").run()
    assert any("Nothing spent today" in m.value and "Pick a longer period" in m.value for m in at.markdown)


# ------------------------------------------------------------ deleting expenses

def test_every_listed_expense_has_its_own_delete_button(workdir):
    write_csv(workdir, sample_rows())
    at = run_app()
    at.button_group(key="tx_range_sel").set_value("All").run()
    delete_keys = [b.key for b in at.button if (b.key or "").startswith("txdel_")]
    assert len(delete_keys) == 10


def test_delete_button_opens_confirmation(workdir):
    write_csv(workdir, sample_rows())
    at = run_app()
    at.button(key="txdel_1").click().run()
    assert_clean(at)
    assert at.button(key="del_confirm").label == "Delete"
    assert at.button(key="del_cancel").label == "Cancel"
    assert len(load()) == 10  # nothing deleted yet


def _confirm_app(row_number: int) -> AppTest:
    """Render the confirmation for one expense on every run (see _dialog_app)."""
    def script(root, n):
        import sys
        sys.path.insert(0, root)
        import auth
        import ui
        auth.require_user()
        df = ui.load_expenses()
        if (df["id"] == n).any():   # after a delete the row is gone; just show the undo bar
            ui.confirm_delete(df[df["id"] == n].iloc[0].to_dict())
        ui.undo_bar()

    at = AppTest.from_function(script, args=(str(ROOT), row_number), default_timeout=30)
    at.session_state["auth_token"] = ME["token"]
    return at


def test_confirm_deletes_exactly_that_expense_and_undo_restores_it(workdir):
    write_csv(workdir, sample_rows())
    before = load()
    target = before[before["id"] == 3].iloc[0]
    at = _confirm_app(3)
    at.run()
    at.button(key="del_confirm").click().run()
    after = load()
    assert len(after) == len(before) - 1
    assert at.session_state["last_deleted"]["description"] == target["description"]

    # Undo brings back the very same expense: same id, same details, nothing new created.
    undo = _confirm_app(1)
    undo.session_state["last_deleted"] = at.session_state["last_deleted"]
    undo.run()
    undo.button(key="undo_delete").click().run()
    restored = load()
    assert restored.equals(before)
    assert "last_deleted" not in undo.session_state


def test_cancel_keeps_the_expense(workdir):
    write_csv(workdir, sample_rows())
    at = _confirm_app(2)
    at.run()
    at.button(key="del_cancel").click().run()
    assert len(load()) == 10


def test_amounts_appear_as_they_are():
    # No figure counts up from zero: a money app shows the number, not a performance of it.
    assert "countUp" not in ui._FX_JS and "toLocaleString" not in ui._FX_JS


# ------------------------------------------------------------- editing expenses

def test_every_listed_expense_has_an_edit_button(workdir):
    write_csv(workdir, sample_rows())
    at = run_app()
    at.button_group(key="tx_range_sel").set_value("All").run()
    assert len([b for b in at.button if (b.key or "").startswith("txedit_")]) == 10


def test_edit_button_opens_a_filled_in_form(workdir):
    write_csv(workdir, sample_rows())
    target = load().iloc[0]
    at = run_app()
    at.button_group(key="tx_range_sel").set_value("All").run()
    at.button(key=f"txedit_{target['id']}").click().run()
    assert_clean(at)
    n = target["id"]
    assert at.text_input(key=f"edit_amount_{n}").value == ui.amount_text(target["amount"])
    assert at.text_input(key=f"edit_description_{n}").value == target["description"]
    assert at.selectbox(key=f"edit_category_{n}").value == target["category"]
    assert at.button(key="FormSubmitter:edit_form-Save changes").label == "Save changes"


def _edit_app(expense_id: int) -> AppTest:
    """Render the edit form for one expense on every run (see _dialog_app)."""
    def script(root, n):
        import sys
        sys.path.insert(0, root)
        import auth
        import ui
        auth.require_user()
        df = ui.load_expenses()
        ui.undo_bar()
        if "last_edited" not in __import__("streamlit").session_state:
            ui.edit_dialog(df[df["id"] == n].iloc[0].to_dict())

    at = AppTest.from_function(script, args=(str(ROOT), expense_id), default_timeout=30)
    at.session_state["auth_token"] = ME["token"]
    return at


def test_saving_an_edit_changes_that_expense_and_undo_restores_it(workdir):
    write_csv(workdir, sample_rows())
    before = load()
    target = before[before["id"] == 3].iloc[0]
    at = _edit_app(3)
    at.run()
    at.text_input(key="edit_amount_3").input("999")
    at.text_input(key="edit_description_3").input("Bowling night")
    at.selectbox(key="edit_category_3").select("Other")
    at.button(key="FormSubmitter:edit_form-Save changes").click().run()
    assert_clean(at)

    after = load()
    assert len(after) == len(before), "editing must not add or remove expenses"
    edited = after[after["id"] == 3].iloc[0]
    assert (edited["amount"], edited["description"], edited["category"]) == (999.0, "Bowling night", "Other")
    assert edited["date"] == target["date"] and edited["payment_method"] == target["payment_method"]
    others = after[after["id"] != 3].reset_index(drop=True)
    assert others.equals(before[before["id"] != 3].reset_index(drop=True)), "other expenses must not change"
    assert any("Saved changes to" in m.value for m in at.markdown)

    # Undo, in a fresh run (AppTest keeps the closed form's fields around otherwise).
    undo = _edit_app(3)
    undo.session_state["last_edited"] = at.session_state["last_edited"]
    undo.run()
    undo.button(key="undo_edit").click().run()
    assert_clean(undo)
    restored = load()[lambda d: d["id"] == 3].iloc[0]
    assert (restored["amount"], restored["description"], restored["category"]) == (
        target["amount"], target["description"], target["category"])


def test_an_edit_with_a_zero_amount_is_refused(workdir):
    write_csv(workdir, sample_rows())
    before = load()
    at = _edit_app(2)
    at.run()
    at.text_input(key="edit_amount_2").input("0")
    at.button(key="FormSubmitter:edit_form-Save changes").click().run()
    assert any("field-error" in m.value and "greater than zero" in m.value for m in at.markdown)
    assert not at.error
    assert load().equals(before)


def test_saving_without_changes_does_nothing(workdir):
    write_csv(workdir, sample_rows())
    before = load()
    at = _edit_app(4)
    at.run()
    at.button(key="FormSubmitter:edit_form-Save changes").click().run()
    assert_clean(at)
    assert load().equals(before)
    assert "last_edited" not in at.session_state
