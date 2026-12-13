import streamlit as st

import ui

df = ui.setup()

if df.empty:
    with ui.band("hero"):
        ui.hero("Insights.", "Insights appear once you've logged a few expenses.")
    st.stop()

t = ui.tokens()
totals = df.groupby("category")["amount"].sum().sort_values(ascending=False)
top_cat, top_amt = totals.index[0], totals.iloc[0]
top_share = top_amt / totals.sum() * 100
largest = df.loc[df["amount"].idxmax()]
freq = df["category"].value_counts()
freq_cat = freq.index[0]
avg = df["amount"].mean()
median = df["amount"].median()
wd = df.dropna(subset=["date"]).groupby(df["date"].dt.day_name())["amount"].sum()
busiest_day = wd.idxmax() if not wd.empty else None

with ui.band("hero"):
    ui.hero("Insights.", f"{top_cat} takes the biggest share of your spending, at <b>{ui.share(top_amt, totals.sum())}</b>.")

# --------------------------------------------------------------- highlights

with ui.band("highlights", alt=True):
    ui.section("Highlights.")
    ui.bento([
        ui.insight_tile("target", ui.cat_color(top_cat), f"{top_cat} is your biggest category.",
                        f"{ui.money(top_amt)} in total, <b>{ui.share(top_amt, totals.sum())}</b> of everything you've spent."),
        ui.insight_tile("receipt", t["negative"], f"Your largest expense was {ui.money(largest['amount'])}.",
                        f"{(largest['description'] or largest['category']).title()} on {largest['date']:%d %B %Y}."),
        ui.insight_tile("repeat", ui.cat_color(freq_cat), f"You spend most often on {freq_cat}.",
                        f"{freq.iloc[0]} of your {len(df)} expenses ({ui.share(freq.iloc[0], len(df))})."),
        # The median is the typical expense; the average gets pulled up by a few big ones.
        ui.insight_tile("spark", t["accent"], f"A typical expense is {ui.money(median)}.",
                        (f"The average is {ui.money(avg)}, pulled up by a few bigger expenses."
                         if avg > median * 1.2 else f"The average, {ui.money(avg)}, is close to that.")
                        + (f" You spend the most on <b>{busiest_day}s</b>." if busiest_day else "")),
    ])

# ---------------------------------------------------------------- breakdown

with ui.band("breakdown"):
    ui.section("Category breakdown.", "All-time totals, largest first.")
    st.markdown(f'<div class="tile" style="max-width:820px;margin:0 auto">{ui.meters(totals)}</div>', unsafe_allow_html=True)

# ---------------------------------------------------------- recommendations

recs = []
if top_share > 40:
    recs.append(("target", t["negative"], f"Set a monthly budget for {top_cat}.",
                 f"It makes up {ui.share(top_amt, totals.sum())} of your spending, so a cap here would have the biggest effect."))
if avg > 500:
    recs.append(("receipt", ui.cat_color("Shopping"), "Wait a day before bigger purchases.",
                 "Your average expense is above ₹500. A short pause helps separate wants from needs."))
if freq_cat == "Food & Drinks":
    recs.append(("repeat", ui.cat_color("Food & Drinks"), "Plan a few meals ahead.",
                 "Food & Drinks is your most frequent expense, and small recurring costs add up fast."))
if freq_cat == "Transport":
    recs.append(("repeat", ui.cat_color("Transport"), "Look at a travel pass.",
                 "Transport is your most frequent expense. A monthly pass or shared rides could cut costs."))
if not recs:
    recs.append(("spark", t["positive"], "Your spending is well balanced.",
                 "No single category dominates. Keep logging to sharpen these suggestions."))

with ui.band("suggestions", alt=True):
    ui.section("Suggestions.", "Based on your history.")
    span = {1: 12, 2: 6}.get(len(recs), 4)
    ui.bento([ui.insight_tile(*r, span=span) for r in recs])
