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

# --------------------------------------------------------------------- hero

with ui.band("hero"):
    if df.empty:
        sub = "Nothing logged yet. Add your first expense to get started."
    else:
        amount = f"<b>{ui.money(hero_df['amount'].sum(), None)}</b>"
        sub = f"You've spent {amount} in {month_name}"
        change = ui.change_phrase(pct, "at this point last month") if is_current else ""
        sub += f", {change}." if change else "."
    ui.hero(f"{ui.greeting()}.", sub, kicker=today.strftime("%A, %d %B"))
    with st.container(key="cta_row", horizontal=True, horizontal_alignment="center", gap="small"):
        if st.button("Add expense", type="primary", key="hero_add"):
            ui.add_dialog()
        st.page_link("views/analytics.py", label="See analytics")
    ui.csv_offer()

# -------------------------------------------------------------------- month

if not df.empty:
    week_start = today - pd.Timedelta(days=today.weekday())
    week_total = df[(df["date"] >= week_start) & (df["date"] <= today)]["amount"].sum()
    ytd = df[df["date"].dt.year == today.year]["amount"].sum()

    # Daily average for this month: spending divided by calendar days, counted from the 1st, or from
    # the day you started logging if that was later. (Dividing by "days with spending" overstates it:
    # ₹30,000 over a month with 10 spending days is ₹1,000 a day, not ₹3,000.)
    month_start = today.replace(day=1)
    since = max(month_start, df["date"].min().normalize())
    days = (today - since).days + 1 if since <= today else 0
    daily = this_month["amount"].sum() / days if days else 0
    if this_month.empty:
        daily_foot = f"Nothing logged in {today:%B} yet"
    elif since > month_start:
        daily_foot = f"Over {days} day{'s' if days != 1 else ''}, since you started on {since.day} {since:%b}"
    else:
        daily_foot = f"Over {days} day{'s' if days != 1 else ''} of {today:%B}"

    with ui.band("month", alt=True):
        ui.section("Your spending at a glance.")
        ui.bento([
            f'<div class="tile s12"><div class="tile-label">Where {month_name} went</div>'
            f'{ui.category_strip(totals)}</div>',
            ui.stat_tile("This week", ui.money(week_total), f"Since {week_start:%a %d %b}"),
            ui.stat_tile("Year to date", ui.money(ytd), f"In {today.year}"),
            ui.stat_tile("Daily average", ui.money(daily), daily_foot),
            ui.stat_tile("All time", ui.money(df["amount"].sum()), f"{len(df)} transactions"),
        ])

# ------------------------------------------------------------- transactions

PERIODS = ["Today", "This week", "This month", "All"]
EMPTY = {
    "Today": "Nothing spent today.",
    "This week": "Nothing spent this week yet.",
    "This month": f"Nothing spent in {today:%B} yet.",
    "All": "Nothing logged yet.",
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
    ui.section("Recent activity.", "Your expenses, newest first.")
    ui.undo_bar()
    if df.empty:
        st.markdown(ui.transaction_list(df), unsafe_allow_html=True)
    else:
        with st.container(key="tx_range", horizontal_alignment="center"):
            period = st.segmented_control(
                "Period", PERIODS, default="This month", key="tx_range_sel",
                label_visibility="collapsed", on_change=_keep_a_period,
            ) or "This month"
        shown = in_period(df, period).sort_values(["date", "id"], ascending=False)
        if shown.empty:
            st.markdown(f'<div class="empty"><h3>{EMPTY[period]}</h3>'
                        f'<p class="muted">Pick a longer period, or add an expense.</p></div>', unsafe_allow_html=True)
        else:
            count = f"{len(shown)} expense{'s' if len(shown) != 1 else ''}"
            st.markdown(f'<p class="tx-summary">{count}, <b>{ui.money(shown["amount"].sum(), None)}</b> in total</p>',
                        unsafe_allow_html=True)
            ui.expense_list(shown)
