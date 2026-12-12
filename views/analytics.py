import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui

df = ui.setup()

with ui.band("hero"):
    ui.hero("Analytics.", "See where your money goes, by period and category.")
    if df.empty:
        ui.empty("No expenses yet", "Use Add expense in the bar at the top, and your charts will appear here.")
        st.stop()
    st.write("")
    with st.container(key="filters", horizontal_alignment="center"):
        period = st.segmented_control("Period", ["1M", "3M", "6M", "1Y", "All"], default="All", key="an_period")
        all_cats = df.groupby("category")["amount"].sum().sort_values(ascending=False).index.tolist()
        cats = st.pills("Categories", all_cats, default=all_cats, selection_mode="multi", key="an_cats")

anchor = df["date"].max()
months_back = {"1M": 1, "3M": 3, "6M": 6, "1Y": 12}.get(period or "All")
view = df[df["category"].isin(cats or [])]
if months_back:
    view = view[view["date"] > anchor - pd.DateOffset(months=months_back)]

if view.empty:
    with ui.band("none", alt=True):
        ui.empty("Nothing matches these filters", "Pick a longer period or turn more categories back on.")
    st.stop()

totals = view.groupby("category")["amount"].sum().sort_values(ascending=False)
top = totals.index[0]
t = ui.tokens()

# ------------------------------------------------------------- glance + trend

with ui.band("glance", alt=True):
    ui.section("At a glance.")
    ui.bento([
        ui.stat_tile("Total spent", ui.money(view["amount"].sum()), f"{len(view)} expenses"),
        ui.stat_tile("Average expense", ui.money(view["amount"].mean()), f"Median {ui.money(view['amount'].median())}"),
        ui.stat_tile("Largest expense", ui.money(view["amount"].max())),
        ui.stat_tile("Top category", top, f"{ui.money(totals.iloc[0])}, {totals.iloc[0] / totals.sum():.0%} of the total", ui.cat_color(top)),
    ])
    with st.container(key="tile_trend"):
        st.markdown('<div class="tile-label">Monthly trend</div>', unsafe_allow_html=True)
        ui.chart(ui.area_chart(ui.monthly_totals(view)), key="trend")

# ---------------------------------------------------------------- categories

with ui.band("cats"):
    ui.section("By category.", "How the total splits across what you buy.")
    left, right = st.columns([1, 1.3], gap="medium")
    with left:
        with st.container(key="tile_donut"):
            ui.chart(ui.donut(totals, 330), key="donut")
    with right:
        st.markdown(f'<div class="tile">{ui.meters(totals)}</div>', unsafe_allow_html=True)

# ------------------------------------------------------------------ payments

with ui.band("pay", alt=True):
    ui.section("How you pay.")
    pm = view.groupby("payment_method")["amount"].agg(["sum", "count"]).sort_values("sum", ascending=True)
    fig = go.Figure(go.Bar(
        x=pm["sum"], y=pm.index, orientation="h", marker=dict(color=t["accent"], cornerradius=8),
        customdata=pm["count"], hovertemplate=ui.tip("₹%{x:,.0f}", "%{y}, %{customdata} payments"),
        width=0.5,
    ))
    fig = ui.style_fig(fig, 60 + 50 * len(pm))
    fig.update_xaxes(tickprefix="₹", gridcolor=t["grid"], showgrid=True)
    fig.update_yaxes(tickprefix="", tickfont=dict(color=t["ink"], size=14))
    with st.container(key="tile_pay"):
        ui.chart(fig, key="pay")
