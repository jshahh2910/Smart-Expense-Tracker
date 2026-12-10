import pandas as pd
import streamlit as st

import ui

df = ui.setup()
ui.page_header("Insights", "Patterns, surfaced.", "What your spending history says about your habits.")

if df.empty:
    st.info("No expenses yet — add one from Overview.")
    st.stop()

t = ui.tokens()
totals = df.groupby("category")["amount"].sum().sort_values(ascending=False)
top_cat, top_amt = totals.index[0], totals.iloc[0]
top_share = top_amt / totals.sum() * 100
largest = df.loc[df["amount"].idxmax()]
freq = df["category"].value_counts()
freq_cat = freq.index[0]
avg = df["amount"].mean()

# Weekday rhythm
wd = df.dropna(subset=["date"]).groupby(df["date"].dt.day_name())["amount"].sum()
busiest_day = wd.idxmax() if not wd.empty else None

# --------------------------------------------------------------- highlights

ui.section("Highlights")
c1, c2 = st.columns(2, gap="medium")
c3, c4 = st.columns(2, gap="medium")
c1.markdown(ui.insight_tile("target", ui.cat_color(top_cat), f"{top_cat} leads your spending",
            f"{ui.money(top_amt)} so far — <b>{top_share:.0f}%</b> of everything you've spent."), unsafe_allow_html=True)
c2.markdown(ui.insight_tile("receipt", t["negative"], f"Largest single expense: {ui.money(largest['amount'])}",
            f"{(largest['description'] or largest['category']).title()} on {largest['date']:%d %B %Y}."), unsafe_allow_html=True)
c3.markdown(ui.insight_tile("repeat", ui.cat_color(freq_cat), f"Most frequent: {freq_cat}",
            f"{freq.iloc[0]} of your {len(df)} transactions ({freq.iloc[0] / len(df):.0%})."), unsafe_allow_html=True)
c4.markdown(ui.insight_tile("spark", t["accent"], f"Typical transaction: {ui.money(avg)}",
            f"Median is {ui.money(df['amount'].median())}"
            + (f" · you spend the most on <b>{busiest_day}s</b>." if busiest_day else ".")), unsafe_allow_html=True)

# ---------------------------------------------------------------- breakdown

ui.section("Category breakdown", "All-time totals, largest first.")
st.markdown(ui.meters(totals), unsafe_allow_html=True)

# ---------------------------------------------------------- recommendations

ui.section("Suggestions", "Generated automatically from your history.")
recs = []
if top_share > 40:
    recs.append(("target", t["negative"], f"Set a budget for {top_cat}",
                 f"It makes up {top_share:.0f}% of your spending. A monthly cap here would have the biggest effect."))
if avg > 500:
    recs.append(("receipt", ui.cat_color("Shopping"), "Watch the bigger tickets",
                 "Your average transaction is above ₹500. Pausing a day before larger purchases helps."))
if freq_cat == "Food & Drinks":
    recs.append(("repeat", ui.cat_color("Food & Drinks"), "Plan a few meals ahead",
                 "Food & Drinks is your most frequent expense — small, recurring costs add up fast."))
if freq_cat == "Transport":
    recs.append(("repeat", ui.cat_color("Transport"), "Look at a travel pass",
                 "Transport is your most frequent expense. Monthly passes or shared rides could cut costs."))
if not recs:
    recs.append(("spark", t["positive"], "Nicely balanced",
                 "No single category dominates your spending. Keep logging to sharpen these insights."))

cols = st.columns(min(len(recs), 3), gap="medium")
for i, rec in enumerate(recs):
    cols[i % len(cols)].markdown(ui.insight_tile(*rec), unsafe_allow_html=True)
