import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui

df = ui.setup()
ui.page_header("Analytics", "Where it all goes.", "Slice your spending by time and category.")

if df.empty:
    st.info("No expenses yet — add one from Overview.")
    st.stop()

# ------------------------------------------------------------------ filters

st.write("")
f1, f2 = st.columns([1, 1.6], vertical_alignment="bottom")
period = f1.segmented_control("Period", ["1M", "3M", "6M", "1Y", "All"], default="All", key="an_period")
all_cats = df.groupby("category")["amount"].sum().sort_values(ascending=False).index.tolist()
cats = f2.pills("Categories", all_cats, default=all_cats, selection_mode="multi", key="an_cats")

anchor = df["date"].max()
months_back = {"1M": 1, "3M": 3, "6M": 6, "1Y": 12}.get(period or "All")
view = df[df["category"].isin(cats or [])]
if months_back:
    view = view[view["date"] > anchor - pd.DateOffset(months=months_back)]

if view.empty:
    st.markdown('<div class="card muted" style="margin-top:24px">Nothing matches these filters.</div>', unsafe_allow_html=True)
    st.stop()

totals = view.groupby("category")["amount"].sum().sort_values(ascending=False)
top = totals.index[0]

# --------------------------------------------------------------------- KPIs

ui.section("At a glance")
ui.stat_row([
    ui.stat_card("Total spent", ui.money(view["amount"].sum())),
    ui.stat_card("Transactions", f"{len(view)}"),
    ui.stat_card("Average expense", ui.money(view["amount"].mean())),
    ui.stat_card("Top category", top, f"{ui.money(totals.iloc[0])} · {totals.iloc[0] / totals.sum():.0%}", ui.cat_color(top)),
])

# ------------------------------------------------------------------- charts

ui.section("Monthly trend")
with st.container(key="card_trend"):
    ui.chart(ui.area_chart(ui.monthly_totals(view)), key="trend")

ui.section("By category")
left, right = st.columns([1, 1.25], gap="medium")
with left:
    with st.container(key="card_donut"):
        ui.chart(ui.donut(totals, 330), key="donut")
with right:
    st.markdown(ui.meters(totals), unsafe_allow_html=True)

# --------------------------------------------------------- payment methods

ui.section("How you pay")
pm = view.groupby("payment_method")["amount"].agg(["sum", "count"]).sort_values("sum", ascending=True)
t = ui.tokens()
fig = go.Figure(go.Bar(
    x=pm["sum"], y=pm.index, orientation="h", marker=dict(color=t["accent"], cornerradius=8),
    customdata=pm["count"], hovertemplate="%{y}<br><b>₹%{x:,.0f}</b> · %{customdata} payments<extra></extra>",
    width=0.55,
))
fig = ui.style_fig(fig, 60 + 46 * len(pm))
fig.update_xaxes(tickprefix="₹", gridcolor=t["grid"], showgrid=True)
fig.update_yaxes(tickprefix="", tickfont=dict(color=t["text"], size=13))
with st.container(key="card_pay"):
    ui.chart(fig, key="pay")
