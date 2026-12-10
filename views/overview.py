from datetime import date

import pandas as pd
import streamlit as st

import expense_manager
import ui

df = ui.setup()
today = pd.Timestamp.today().normalize()


# ------------------------------------------------------------------ dialogs

@st.dialog("New expense")
def add_dialog():
    with st.form("add_form", clear_on_submit=True, border=False):
        amount = st.number_input("Amount (₹)", min_value=0.0, step=10.0, value=None, placeholder="0.00")
        description = st.text_input("Description", placeholder="e.g. Coffee with Aarav")
        c1, c2 = st.columns(2)
        category = c1.selectbox("Category", ui.CATEGORIES)
        payment = c2.selectbox("Paid with", ui.PAYMENT_METHODS)
        when = st.date_input("Date", value=date.today(), max_value=date.today(), format="DD/MM/YYYY")
        if st.form_submit_button("Add expense", type="primary", use_container_width=True):
            if not amount:
                st.error("Enter an amount greater than zero.")
                return
            expense_manager.add_expense(amount, category, description.strip(), when.strftime("%d/%m/%Y"), payment)
            st.session_state.toast = f"Added {ui.money(amount, 2)} · {category}"
            st.rerun()


@st.dialog("Remove an expense")
def delete_dialog():
    ordered = df.sort_values(["date", "row"], ascending=False)
    options = {
        int(r.row): f"{r.date:%d %b %Y} · {(r.description or r.category).title()} · {ui.money(r.amount, 2)}"
        for r in ordered.itertuples()
    }
    choice = st.selectbox("Transaction", list(options), format_func=options.get)
    st.caption("This permanently removes the entry from expenses.csv.")
    if st.button("Delete", type="primary", use_container_width=True, disabled=choice is None):
        try:
            expense_manager.delete_expense(choice)
            st.session_state.toast = "Expense removed"
            st.rerun()
        except ValueError as e:
            st.error(str(e))


if msg := st.session_state.pop("toast", None):
    st.toast(msg, icon=":material/check_circle:")

# ------------------------------------------------------------------- header

ui.page_header(today.strftime("%A, %d %B"), f"{ui.greeting()}.",
               "Here's where your money has been going — at a glance.")

# --------------------------------------------------------------------- hero

this_month = df[(df["date"].dt.year == today.year) & (df["date"].dt.month == today.month)]
last_ref = today - pd.DateOffset(months=1)
last_month_to_date = df[(df["date"].dt.year == last_ref.year) & (df["date"].dt.month == last_ref.month)
                        & (df["date"].dt.day <= today.day)]
month_total = this_month["amount"].sum()
prev_total = last_month_to_date["amount"].sum()
pct = (month_total - prev_total) / prev_total * 100 if prev_total else None

# If nothing this month yet, show the most recent month with data so the hero is never empty.
hero_df, hero_label = this_month, f"Spent in {today:%B}"
if this_month.empty and not df.empty:
    latest = df["date"].max()
    hero_df = df[(df["date"].dt.year == latest.year) & (df["date"].dt.month == latest.month)]
    hero_label = f"Spent in {latest:%B %Y} · your latest month"

hero_total = hero_df["amount"].sum()
whole, frac = f"{hero_total:,.2f}".split(".")
totals = hero_df.groupby("category")["amount"].sum().sort_values(ascending=False)

st.markdown(
    f"""<div class="hero">
      <div class="hero-label">{hero_label}</div>
      <div style="display:flex;align-items:flex-end;gap:16px;flex-wrap:wrap">
        <div class="hero-amount compact">₹{whole}<small>.{frac}</small></div>
        <div style="padding-bottom:10px">{ui.change_chip(pct) if hero_df is this_month else ''}
          <span class="muted" style="font-size:13px;margin-left:6px">{'vs. same point last month' if hero_df is this_month and pct is not None else ''}</span></div>
      </div>
      {ui.category_strip(totals) if not totals.empty else '<p class="muted" style="margin-top:18px">No spending recorded yet.</p>'}
    </div>""",
    unsafe_allow_html=True,
)

st.write("")
a, b, _ = st.columns([1.6, 1.2, 5])
if a.button("Add expense", icon=":material/add:", type="primary", use_container_width=True):
    add_dialog()
if b.button("Remove", icon=":material/delete:", use_container_width=True, disabled=df.empty):
    delete_dialog()

# -------------------------------------------------------------------- stats

week_start = today - pd.Timedelta(days=today.weekday())
week_total = df[df["date"] >= week_start]["amount"].sum()
days = df["date"].dt.normalize().nunique()
ytd = df[df["date"].dt.year == today.year]["amount"].sum()

ui.section("Summary")
ui.stat_row([
    ui.stat_card("This week", ui.money(week_total), f"Since {week_start:%a %d %b}"),
    ui.stat_card("Year to date", ui.money(ytd), f"{today.year}"),
    ui.stat_card("Daily average", ui.money(df['amount'].sum() / days if days else 0), f"Across {days} active days"),
    ui.stat_card("All time", ui.money(df["amount"].sum()), f"{len(df)} transactions"),
])

# ------------------------------------------------------------- transactions

ui.section("Recent activity", "Your latest transactions, newest first.")
show_all = st.session_state.get("show_all_tx", False)
recent = df.sort_values(["date", "row"], ascending=False)
st.markdown(ui.transaction_list(recent if show_all else recent.head(8)), unsafe_allow_html=True)

if len(df) > 8:
    st.button("Show less" if show_all else f"Show all {len(df)} transactions", type="tertiary",
              on_click=lambda: st.session_state.update(show_all_tx=not show_all))
