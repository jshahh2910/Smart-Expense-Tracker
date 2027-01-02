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

# Today's date, the page's name and the month's total; its two actions on the same row at the right.
with ui.band("hero"):
    figure = label = ""
    if df.empty:
        sub = "Nothing logged yet. Add your first expense to get started."
    else:
        figure = ui.money(hero_df["amount"].sum(), None)
        label = f"Spent in {month_name}" + (" so far" if is_current else "")
        change = ui.change_phrase(pct, "at this point last month") if is_current else ""
        sub = f"{change[0].upper()}{change[1:]}." if change else ""
    date = f'<time datetime="{today:%Y-%m-%d}">{today:%A}, {today.day} {today:%B}</time>'
    with st.container(key="page_head", horizontal=True, vertical_alignment="bottom", gap="medium"):
        ui.hero("Overview", sub, kicker=date, figure=figure, label=label)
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
        ui.bento([f'<div class="tile s12 flat"><div class="tile-label">Where {month_name} went</div>'
                  f'{ui.category_strip(totals)}</div>'])
        ui.bento([ui.stat_tile(label, value, foot, span=span) for label, value, foot in figures], cls="stats")

# ------------------------------------------------------------- transactions

PERIODS = ["Today", "This week", "This month", "All"]
PAGE = 50       # rows shown at first, and added by each "Show more": every row is a few widgets
EMPTY = {
    "Today": "Nothing spent today",
    "This week": "Nothing spent this week yet",
    "This month": f"Nothing spent in {today:%B} yet",
    "All": "Nothing logged yet",
}


def _keep_a_period():
    """Clicking the selected period again would clear it; keep the last choice instead. Picking a
    shorter period also drops a date range set in Filters, since the two would only fight."""
    s = st.session_state
    if s.tx_range_sel is None:
        s.tx_range_sel = s.get("tx_range_last", "This month")
    s.tx_range_last = s.tx_range_sel
    if s.tx_range_sel != "All":
        s.tx_dk = s.get("tx_dk", 0) + 1          # a fresh, empty date field


def _dates_chosen(key):
    """A date range is a period of its own: look for it among everything, not just this month."""
    if st.session_state.get(key):
        st.session_state.tx_range_sel = st.session_state.tx_range_last = "All"


def _clear_filters():
    """Fresh, empty filter fields (new keys), and the search box emptied."""
    s = st.session_state
    s.tx_fk = s.get("tx_fk", 0) + 1
    s.tx_dk = s.get("tx_dk", 0) + 1
    s.tx_q = ""


def _show_more():
    st.session_state.tx_limit = st.session_state.get("tx_limit", PAGE) + PAGE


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
                # default only the first time: later the choice lives in session state, and a
                # default as well would make Streamlit warn that the value was set twice
                period = st.segmented_control(
                    "Period", PERIODS, key="tx_range_sel", label_visibility="collapsed", on_change=_keep_a_period,
                    default=None if "tx_range_sel" in st.session_state else "This month",
                ) or "This month"
    ui.undo_bar()
    if df.empty:
        st.markdown(ui.transaction_list(df), unsafe_allow_html=True)
    else:
        s = st.session_state
        fk, dk = s.get("tx_fk", 0), s.get("tx_dk", 0)
        # Read the filters first (session state already holds what was picked), so the Filters button
        # can show they're on before its menu is drawn.
        cats, pays = s.get(f"tx_f_cat_{fk}") or [], s.get(f"tx_f_pay_{fk}") or []
        lo_text, hi_text = s.get(f"tx_f_min_{fk}", ""), s.get(f"tx_f_max_{fk}", "")
        lo, hi = ui.parse_rupees(lo_text), ui.parse_rupees(hi_text)
        if lo is not None and hi is not None and lo > hi:
            lo, hi = hi, lo                          # "from 900 to 200" means 200 to 900
        dates = tuple(s.get(f"tx_f_dates_{dk}") or ())
        start, end = (dates[0], dates[-1]) if dates else (None, None)
        on = sum([bool(cats), bool(pays), lo is not None or hi is not None, bool(dates)])

        with st.container(key="tx_tools", horizontal=True, vertical_alignment="center", gap="small"):
            query = st.text_input("Search expenses", key="tx_q", placeholder="Search", label_visibility="collapsed",
                                  icon=":material/search:", max_chars=60)
            with st.container(key="tx_filters_on" if on else "tx_filters_off", width="content"):
                with st.popover(f"Filters ({on})" if on else "Filters", icon=":material/tune:", key="tx_filters"):
                    st.multiselect("Category", ui.CATEGORIES, key=f"tx_f_cat_{fk}", placeholder="Any category")
                    st.multiselect("Paid with", ui.PAYMENT_METHODS, key=f"tx_f_pay_{fk}", placeholder="Any way")
                    c1, c2 = st.columns(2)
                    c1.text_input("From (₹)", key=f"tx_f_min_{fk}", placeholder="0", max_chars=20)
                    c2.text_input("To (₹)", key=f"tx_f_max_{fk}", placeholder="Any", max_chars=20)
                    if (lo_text.strip() and lo is None) or (hi_text.strip() and hi is None):
                        st.markdown('<p class="field-hint bad" role="alert">Type an amount, like 500 or 1,850.</p>', unsafe_allow_html=True)
                    st.date_input("Dates", value=(), max_value=today.date(), format="DD/MM/YYYY", key=f"tx_f_dates_{dk}",
                                  on_change=_dates_chosen, args=(f"tx_f_dates_{dk}",))
                    st.button("Clear filters", key="tx_f_clear", type="tertiary", on_click=_clear_filters,
                              disabled=not (on or query))

        searching = bool((query or "").strip()) or bool(on)
        shown = ui.match_expenses(in_period(df, period), query, cats, pays, lo, hi, start, end)
        shown = shown.sort_values(["date", "id"], ascending=False)
        # A new search, filter or period starts the list from the top again.
        sig = (period, (query or "").strip().lower(), tuple(cats), tuple(pays), lo, hi, start, end)
        if s.get("tx_sig") != sig:
            s.tx_sig, s.tx_limit = sig, PAGE
        limit = s.get("tx_limit", PAGE)

        if shown.empty and searching:
            where = "" if period == "All" else f" in {period.lower()}" if period != "Today" else " today"
            st.markdown(f'<div class="empty"><h3>No expenses match{where}</h3>'
                        f'<p class="muted">Try another word, a longer period, or fewer filters.</p></div>',
                        unsafe_allow_html=True)
            st.button("Clear search and filters", key="tx_clear_empty", on_click=_clear_filters)
        elif shown.empty:
            st.markdown(f'<div class="empty"><h3>{EMPTY[period]}</h3>'
                        f'<p class="muted">Pick a longer period, or add an expense.</p></div>', unsafe_allow_html=True)
        else:
            n = len(shown)
            count = f"{n} expense{'s' if n != 1 else ''}" + (" match" if searching and n != 1 else " matches" if searching else "")
            st.markdown(f'<p class="tx-summary" role="status">{count}, <b>{ui.money(shown["amount"].sum(), None)}</b> in total</p>',
                        unsafe_allow_html=True)
            ui.expense_list(shown, limit=limit)
            if n > limit:
                more = min(PAGE, n - limit)
                with st.container(key="tx_more_row", horizontal=True, vertical_alignment="center", gap="small"):
                    st.button(f"Show {more} more", key="tx_more", on_click=_show_more)
                    st.markdown(f'<p class="tx-more-note">{limit} of {n} shown</p>', unsafe_allow_html=True)
