import pandas as pd
import streamlit as st

import clock
import ui

df = ui.setup()
today = clock.today()

this_month = df[(df["date"].dt.year == today.year) & (df["date"].dt.month == today.month)]
hero_df, ref = ui.latest_month(df)
is_current = not this_month.empty or df.empty

last_ref = today - pd.DateOffset(months=1)
last_to_date = df[(df["date"].dt.year == last_ref.year) & (df["date"].dt.month == last_ref.month)
                  & (df["date"].dt.day <= today.day)]
prev_total = last_to_date["amount"].sum()
pct = (this_month["amount"].sum() - prev_total) / prev_total * 100 if prev_total else None
totals = hero_df.groupby("category")["amount"].sum().sort_values(ascending=False)
month_name = f"{today:%B}" if is_current else f"{ref:%B %Y}"

# ---------------------------------------------------------------- page head

# The page's name, today's date and the month's total on the left; its two actions on the
# same row at the right, bottom-aligned with the sentence, like a native app's title bar.
with ui.band("hero"):
    if df.empty:
        sub = "Nothing logged yet. Add your first expense to get started."
    else:
        amount = f"<b>{ui.money(hero_df['amount'].sum(), None)}</b>"
        sub = f"You've spent {amount} in {month_name}"
        change = ui.change_phrase(pct, "at this point last month") if is_current else ""
        sub += f", {change}." if change else "."
    date = f'<time datetime="{today:%Y-%m-%d}">{today:%A}, {today.day} {today:%B}</time>'
    with st.container(key="page_head", horizontal=True, vertical_alignment="bottom", gap="medium"):
        ui.hero("Overview", sub, kicker=date)
        with st.container(key="cta_row", horizontal=True, width="content", gap="small"):
            st.page_link("views/analytics.py", label="See analytics")
            if st.button("Add expense", type="primary", key="hero_add"):
                ui.add_dialog()
    ui.csv_offer()
    ui.categories_offer()

# -------------------------------------------------------------------- month

if not df.empty:
    week_start = today - pd.Timedelta(days=today.weekday())
    week_total = df[(df["date"] >= week_start) & (df["date"] <= today)]["amount"].sum()
    ytd = df[df["date"].dt.year == today.year]["amount"].sum()

    # Daily average for this month, by the same rule as Analytics (clock.days_counted): calendar
    # days from the 1st, or from the day you started logging if that was later.
    month_start = today.replace(day=1)
    days, since = clock.days_counted(today.to_period("M"), df["date"].min(), today)
    daily = this_month["amount"].sum() / days if days else 0
    if this_month.empty:
        daily_foot = f"Nothing logged in {today:%B} yet"
    elif since > month_start:
        daily_foot = f"Over {days} day{'s' if days != 1 else ''}, since you started on {since.day} {since:%b}"
    else:
        daily_foot = f"Over {days} day{'s' if days != 1 else ''} of {today:%B}"

    # Only figures that say something new. On day one This week, Year to date and All time are all
    # the same number, and a daily average of one day is just that day: those wait for history.
    month_total = this_month["amount"].sum()
    all_total = df["amount"].sum()
    first_day = df["date"].min().normalize()

    def differs(a, b):
        return round(float(a), 2) != round(float(b), 2)

    figures = []
    if differs(week_total, month_total):
        figures.append(("This week", ui.money(week_total, None), f"Since {week_start:%a %d %b}"))
    if days >= 7:
        figures.append(("Daily average", ui.money(daily), daily_foot))
    if differs(ytd, month_total):
        figures.append(("Year to date", ui.money(ytd, None), f"In {today.year}"))
    if differs(all_total, ytd):
        n = len(df)
        figures.append(("All time", ui.money(all_total, None), f"{n} expense{'s' if n != 1 else ''}"))
    if not figures:
        n = len(df)
        figures.append(("Since you started", ui.money(all_total, None),
                        f"{n} expense{'s' if n != 1 else ''} since {first_day.day} {first_day:%b}. "
                        "Weekly, daily and yearly figures appear as your history grows."))
    span = {1: 12, 2: 6, 3: 4}.get(len(figures), 3)

    with ui.band("month"):
        ui.bento([f'<div class="tile s12"><div class="tile-label">Where {month_name} went</div>'
                  f'{ui.category_strip(totals)}</div>'])
        ui.bento([ui.stat_tile(label, value, foot, span=span) for label, value, foot in figures], cls="stats")

# ------------------------------------------------------------- transactions

PERIODS = ["Today", "This week", "This month", "All"]
EMPTY = {
    "Today": "Nothing spent today",
    "This week": "Nothing spent this week yet",
    "This month": f"Nothing spent in {today:%B} yet",
    "All": "Nothing logged yet",
}


def _keep_a_period():
    """Clicking the selected period again would clear it; keep the last choice instead."""
    if st.session_state.tx_range_sel is None:
        st.session_state.tx_range_sel = st.session_state.get("tx_range_last", "This month")
    st.session_state.tx_range_last = st.session_state.tx_range_sel


def in_period(frame, period):
    day = frame["date"].dt.normalize()
    if period == "Today":
        return frame[day == today]
    if period == "This week":
        return frame[(day >= today - pd.Timedelta(days=today.weekday())) & (day <= today)]
    if period == "This month":
        return frame[(frame["date"].dt.year == today.year) & (frame["date"].dt.month == today.month)]
    return frame


with ui.band("activity"):
    # The heading and its period switch share a row: the switch belongs to the list below.
    with st.container(key="section_row", horizontal=True, vertical_alignment="bottom", gap="medium"):
        ui.section("Recent activity", "Your expenses, newest first.")
        if not df.empty:
            with st.container(key="tx_range", width="content"):
                period = st.segmented_control(
                    "Period", PERIODS, default="This month", key="tx_range_sel",
                    label_visibility="collapsed", on_change=_keep_a_period,
                ) or "This month"
    ui.undo_bar()
    if df.empty:
        st.markdown(ui.transaction_list(df), unsafe_allow_html=True)
    else:
        shown = in_period(df, period).sort_values(["date", "id"], ascending=False)
        if shown.empty:
            st.markdown(f'<div class="empty"><h3>{EMPTY[period]}</h3>'
                        f'<p class="muted">Pick a longer period, or add an expense.</p></div>', unsafe_allow_html=True)
        else:
            count = f"{len(shown)} expense{'s' if len(shown) != 1 else ''}"
            st.markdown(f'<p class="tx-summary">{count}, <b>{ui.money(shown["amount"].sum(), None)}</b> in total</p>',
                        unsafe_allow_html=True)
            ui.expense_list(shown)
