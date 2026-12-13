import calendar

import pandas as pd
import streamlit as st

import clock
import predictor
import ui

df = ui.setup()

if df.empty:
    with ui.band("hero"):
        ui.hero("Forecast.", "Log a few weeks of spending and a forecast will appear here.")
    st.stop()

today = clock.today()
eom = predictor.predict_monthly_expense(df, today)
nxt = predictor.predict_next_month(df, today)
t = ui.tokens()

cur = today.to_period("M")
months = ui.monthly_totals(df)
if len(months) and months.index[-1] < cur:  # make sure the chart reaches the current month
    months = months.reindex(pd.period_range(months.index[0], cur, freq="M"))
if cur in months.index and pd.isna(months[cur]):
    months[cur] = 0.0                        # this month so far: a real ₹0, not a gap
next_label = f"{(cur + 1).to_timestamp():%B}"
nxt_value = nxt["prediction"] if nxt else None
n = len(nxt["recent_months"]) if nxt else 0

# --------------------------------------------------------------------- hero

with ui.band("hero"):
    if nxt_value is None:
        ui.hero("Forecast.", "Log a few more expenses and a forecast will appear here.")
        st.stop()
    ui.hero("Forecast.", f"Expect about <b>{ui.money(nxt_value)}</b> in {next_label}.")
    lines = []
    if eom:
        lines.append(f"{today:%B} is on track for about {ui.money(eom['predicted_total'])}.")
    lines.append(f"Based on the middle value of your last {n} month{'s' if n != 1 else ''} with expenses.")
    st.markdown(f'<p class="muted" style="text-align:center;margin-top:12px;line-height:1.6">{"<br>".join(lines)}</p>',
                unsafe_allow_html=True)

# --------------------------------------------------------------- this month

with ui.band("pace", alt=True):
    ui.section(f"{today:%B} so far.")
    if eom:
        spent, projected = eom["total_spent"], eom["predicted_total"]
        frac_done = spent / projected if projected else 0
        if eom["method"] == "typical":
            foot = (f"{eom['days_left']} of {eom['days_in_month']} days left. At your usual pace, "
                    f"that's about {ui.money(eom['remaining'])} more.")
        else:
            foot = (f"{eom['days_left']} of {eom['days_in_month']} days left. There's no earlier month to compare "
                    f"with yet, so this extends {today:%B}'s own pace.")
        ring_tile = (
            f'<div class="tile s6"><div class="ring-wrap" style="height:100%">'
            f'<div style="position:relative">{ui.ring(frac_done, t["accent"])}'
            f'<div style="position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center">'
            f'<div class="num" style="font-size:30px;font-weight:600">{frac_done:.0%}</div>'
            f'<div class="muted" style="font-size:13px">of projection</div></div></div></div></div>'
        )
        ui.bento([
            ring_tile,
            f'<div class="tile s6"><div class="kv-label">Spent so far</div><div class="kv-value">{ui.money(spent)}</div>'
            f'<div class="kv-label">Projected by month end</div><div class="kv-value">{ui.money(projected)}</div>'
            f'<div class="tile-foot">{foot}</div></div>',
        ])
    else:
        ui.empty(f"Nothing logged in {today:%B} yet", "Your projection appears once you add an expense this month.")
    with st.container(key="tile_forecast"):
        st.markdown('<div class="tile-label">Trajectory</div><div class="tile-foot">Monthly totals. '
                    'The dotted line runs from this month\'s projection to next month\'s forecast.</div>',
                    unsafe_allow_html=True)
        ui.chart(ui.area_chart(months, forecast=nxt_value, projection=eom["predicted_total"] if eom else None,
                               height=340), key="fc")

# ----------------------------------------------------------------- history

with ui.band("history"):
    ui.section("Month by month.", "The last twelve months, plus the forecast.")
    peak = max(months.max(skipna=True) if months.notna().any() else 0, nxt_value,
               eom["predicted_total"] if eom else 0) or 1
    rows = [(f"{(cur + 1).to_timestamp():%B %Y}", nxt_value, "Forecast")]
    for period, amt in list(months.items())[::-1][:12]:
        tag = "So far" if period == cur else ("Nothing logged" if pd.isna(amt) else "")
        rows.append((period.strftime("%B %Y"), 0.0 if pd.isna(amt) else amt, tag))
    html_rows = "".join(
        f'<div class="meter-row" style="grid-template-columns:minmax(230px,auto) 1fr auto">'
        f'<div style="font-size:15px;font-weight:600">{label}{f"<span class=tag>{tag}</span>" if tag else ""}</div>'
        f'<div class="meter"><i style="--c:{t["accent"]};width:{amt / peak * 100:.1f}%;opacity:{0.45 if tag == "Forecast" else 1}"></i></div>'
        f'<div class="meter-amt">{"" if tag == "Nothing logged" else ui.money(amt)}</div></div>'
        for label, amt, tag in rows
    )
    st.markdown(f'<div class="tile">{html_rows}</div>', unsafe_allow_html=True)
    st.write("")
    with st.expander("How the forecast works"):
        st.markdown(
            "- **This month's projection** is what you've already spent, plus your usual pace for the days "
            "that are left. Your usual pace comes from a *typical month*: the middle value of your last six "
            "complete months, so one unusually big month can't swing it.\n"
            "- **Next month** is the middle value of your last six months with expenses, counting this month "
            "as its projection rather than its partial total.\n"
            "- Months with nothing logged are skipped, so gaps in your logging don't drag the forecast to zero.\n"
            "- Big one-off purchases count toward the month they happened in, but don't inflate future months."
        )
