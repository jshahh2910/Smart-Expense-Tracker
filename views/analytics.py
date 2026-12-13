import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import clock
import ui

df = ui.setup()
today = clock.today()

# Calendar periods ending today, the same meaning "month" has on Overview and Forecast.
PERIODS = {
    "This month": lambda: today.replace(day=1),
    "3 months": lambda: (today.to_period("M") - 2).start_time,
    "6 months": lambda: (today.to_period("M") - 5).start_time,
    "This year": lambda: today.replace(month=1, day=1),
    "All time": lambda: None,
}

with ui.band("hero"):
    ui.hero("Analytics.", "See where your money goes, by period and category.")
    if df.empty:
        ui.empty("No expenses yet", "Use Add expense in the bar at the top, and your charts will appear here.")
        st.stop()
    st.write("")
    with st.container(key="filters", horizontal_alignment="center"):
        period = st.segmented_control("Period", list(PERIODS), default="All time", key="an_period") or "All time"
        start = PERIODS[period]()
        first = start if start is not None else df["date"].min()
        same_year = first.year == today.year
        st.markdown(f'<p class="range-note">{first.day} {first:%b}{"" if same_year else f" {first.year}"} – '
                    f'{today.day} {today:%b %Y}</p>', unsafe_allow_html=True)
        all_cats = df.groupby("category")["amount"].sum().sort_values(ascending=False).index.tolist()
        cats = st.pills("Categories", all_cats, default=all_cats, selection_mode="multi", key="an_cats")

in_range = df[df["date"] <= today] if start is None else df[(df["date"] >= start) & (df["date"] <= today)]
view = in_range[in_range["category"].isin(cats or [])]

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
        ui.stat_tile("Typical expense", ui.money(view["amount"].median()), f"Average {ui.money(view['amount'].mean())}"),
        ui.stat_tile("Largest expense", ui.money(view["amount"].max())),
        ui.stat_tile("Top category", top, f"{ui.money(totals.iloc[0])}, {ui.share(totals.iloc[0], totals.sum())} of the total", ui.cat_color(top)),
    ])
    with st.container(key="tile_trend"):
        st.markdown('<div class="tile-label">Monthly trend</div>', unsafe_allow_html=True)
        ui.chart(ui.area_chart(ui.monthly_totals(view, logged=df)), key="trend")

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
        customdata=[[ui.money(v), c] for v, c in zip(pm["sum"], pm["count"])],
        hovertemplate=ui.tip("%{customdata[0]}", "%{y}, %{customdata[1]} payments"),
        width=0.5,
    ))
    fig = ui.style_fig(fig, 60 + 50 * len(pm))
    fig.update_xaxes(gridcolor=t["grid"], showgrid=True)
    ui.money_axis(fig, "x", float(pm["sum"].max()))
    fig.update_yaxes(tickprefix="", tickfont=dict(color=t["ink"], size=14))
    with st.container(key="tile_pay"):
        ui.chart(fig, key="pay")
