import calendar

import pandas as pd
import streamlit as st

import predictor
import ui

df = ui.setup()
ui.page_header("Forecast", "What's coming.", "Projections built from your own spending rhythm.")

if df.empty:
    st.info("No expenses yet — add one from Overview.")
    st.stop()

eom = predictor.predict_monthly_expense()
nxt = predictor.predict_next_month()
months = ui.monthly_totals(df)
t = ui.tokens()

# -------------------------------------------------------------------- hero

latest = df["date"].max()
next_label = (latest + pd.DateOffset(months=1)).strftime("%B")
nxt_value = nxt["prediction"] if nxt else 0
# Compare against the last *complete* month — the latest one is usually still in progress.
ref = months.iloc[:-1] if len(months) > 1 else months
ref_label = ref.index[-1].strftime("%B") if len(ref) else ""
last_actual = ref.iloc[-1] if len(ref) else 0
pct = (nxt_value - last_actual) / last_actual * 100 if last_actual else None

left, right = st.columns([1.35, 1], gap="medium")
with left:
    whole, frac = f"{nxt_value:,.2f}".split(".")
    st.markdown(
        f"""<div class="hero" style="min-height:270px">
          <div class="hero-label">Expected spending in {next_label}</div>
          <div class="hero-amount">₹{whole}<small>.{frac}</small></div>
          <div style="margin-top:18px">{ui.change_chip(pct)}
            <span class="muted" style="font-size:13px;margin-left:6px">vs. {ref_label}'s {ui.money(last_actual)}</span></div>
          <p class="muted" style="margin:22px 0 0;font-size:14px;line-height:1.5">
            Based on the average of your last {len(nxt['recent_months']) if nxt else 0} months of spending.</p>
        </div>""",
        unsafe_allow_html=True,
    )
with right:
    if eom:
        spent, projected = eom["total_spent"], eom["predicted_total"]
        frac_done = spent / projected if projected else 0
        days_in = calendar.monthrange(latest.year, latest.month)[1]
        st.markdown(
            f"""<div class="card" style="min-height:270px">
              <div class="stat-label">{latest:%B} pace</div>
              <div class="ring-wrap" style="margin-top:16px">
                <div style="position:relative">{ui.ring(frac_done, t['accent'])}
                  <div style="position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center">
                    <div style="font-size:24px;font-weight:700;letter-spacing:-.03em">{frac_done:.0%}</div>
                    <div class="muted" style="font-size:12px">of projection</div></div></div>
                <div>
                  <div class="stat-foot">Spent so far</div><div style="font-size:20px;font-weight:650">{ui.money(spent)}</div>
                  <div class="stat-foot" style="margin-top:10px">Projected month-end</div><div style="font-size:20px;font-weight:650">{ui.money(projected)}</div>
                  <div class="stat-foot" style="margin-top:10px">{ui.money(eom['daily_average'])}/day · {eom['days_left']} of {days_in} days left</div>
                </div></div></div>""",
            unsafe_allow_html=True,
        )

# ------------------------------------------------------------------- chart

ui.section("Trajectory", "Monthly totals, with next month's projection dotted.")
with st.container(key="card_forecast"):
    ui.chart(ui.area_chart(months, forecast=nxt_value if nxt else None, height=360), key="fc")

# ----------------------------------------------------------------- history

ui.section("Month by month", "The last twelve months, plus the forecast.")
peak = max(months.max(), nxt_value) or 1
rows = []
for period, amt in list(months.items())[::-1][:12]:
    rows.append((period.strftime("%B %Y"), amt, False))
rows.insert(0, (f"{next_label} {(latest + pd.DateOffset(months=1)).year}", nxt_value, True))
FC_BADGE = ' <span class="chip neutral" style="font-size:11px;padding:2px 8px;margin-left:4px">Forecast</span>'
html_rows = "".join(
    f'<div class="meter-row" style="grid-template-columns:150px 1fr auto">'
    f'<div style="font-size:14px;font-weight:550">{label}'
    f'{FC_BADGE if is_fc else ""}</div>'
    f'<div class="meter"><i style="width:{amt / peak * 100:.1f}%;background:{t["accent"]};'
    f'opacity:{0.45 if is_fc else 1};animation-delay:{i * 50}ms"></i></div>'
    f'<div class="meter-amt">{ui.money(amt)}</div></div>'
    for i, (label, amt, is_fc) in enumerate(rows)
)
st.markdown(f'<div class="card">{html_rows}</div>', unsafe_allow_html=True)

st.write("")
with st.expander("How is this forecast made?"):
    st.markdown(
        "- **Month-end projection** takes what you've spent so far in the latest month, "
        "divides by the days elapsed, and extends that daily rate to the full month.\n"
        "- **Next month** is the average of your three most recent monthly totals.\n"
        "- Both get more reliable as you log more months of data."
    )
