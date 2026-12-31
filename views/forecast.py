"""Forecast: one question, answered plainly. Is this month normal, and where is it heading?

Everything comes from predictor.month_outlook, which also decides how much can honestly be
said: nothing before two weeks of logging, your own pace before two complete months, and
after that this month against your usual range, day by day.
"""

import html

import pandas as pd
import streamlit as st

import clock
import predictor
import ui

df = ui.setup()
today = clock.today()
o = predictor.month_outlook(df, today)
month_name = f"{today:%B}"

# ---------------------------------------------------------------------- empty / learning

if o["stage"] == "empty":
    with ui.band("hero_compact"):
        ui.hero("Forecast", "Log your spending for two weeks and a forecast appears here.")
        with st.container(horizontal_alignment="left"):
            if st.button("Add expense", type="primary", key="fc_empty_add"):
                ui.add_dialog()
    st.stop()

if o["stage"] == "learning":
    left = o["days_to_go"]
    with ui.band("hero_compact"):
        ui.hero("Forecast", f"Still learning your spending. A forecast appears in <b>{left} day{'s' if left != 1 else ''}</b>.")
        frac = o["logging_days"] / predictor.MIN_LOGGING_DAYS
        st.markdown(
            f'<div class="learn"><div class="learn-bar"><i style="--f:{frac:.3f}"></i></div>'
            f'<p class="md-hint">{o["logging_days"]} of {predictor.MIN_LOGGING_DAYS} days logged. '
            f'So far in {month_name}: {ui.money(o["spent"], None)}.</p></div>', unsafe_allow_html=True)
    st.stop()

quiet = clock.quiet_since(df.loc[df["date"] <= today, "date"].max(), today)
if quiet is not None:      # stopped logging: comparing an empty month with usual would be untrue
    with ui.band("hero_compact"):
        ui.hero("Forecast", f"You haven't logged anything since <b>{clock.short_date(quiet, today)}</b>.")
        st.markdown('<p class="md-hint">A forecast works from what you\'ve spent lately. Add what you\'ve spent '
                    'since then, and it picks up again.</p>', unsafe_allow_html=True)
        with st.container(horizontal_alignment="left"):
            if st.button("Add expense", type="primary", key="fc_quiet_add"):
                ui.add_dialog()
    st.stop()

# ---------------------------------------------------------------------- headline

end = o["end"]
last_day = o["days_left"] == 0      # the month ends today: there's no "rest of the month" to forecast
one_offs = o["one_offs"]
names = [html.escape(r["description"] or r["category"]) for _, r in one_offs.iterrows()]
one_off_text = ""
if names:
    listed = names[0] if len(names) == 1 else f"{names[0]} and {len(names) - 1} more"
    one_off_text = f"That includes {listed} ({ui.money(one_offs['amount'].sum(), None)}), a one-off. "

if o["stage"] == "usual":
    gap = o["gap_now"]
    if abs(gap) < max(0.08 * o["usual_now"], 100):
        if last_day:
            pace = f"{'Leaving that aside, it' if names else 'It'}'s about a usual month for you."
        else:
            pace = f"Leaving that aside, you're spending about as usual for {month_name}." if names else \
                   f"You're spending about as usual for this point in {month_name}."
    else:
        pace = (f"{'Leaving that aside, you' if names else 'You'}'re {ui.money(abs(gap))} "
                f"{'over' if gap > 0 else 'under'} a usual month." if last_day else
                f"{'Leaving that aside, you' if names else 'You'}'re {ui.money(abs(gap))} "
                f"{'ahead of' if gap > 0 else 'under'} a usual {month_name} by now.")
    sub = f"{month_name} is heading for about <b>{ui.money(end['mid'])}</b>."
    detail = one_off_text + pace
else:
    need = o["months_needed"]
    sub = f"At your pace so far, {month_name} is heading for about <b>{ui.money(end['mid'])}</b>."
    detail = (one_off_text + f"After {need} more full month{'s' if need != 1 else ''} of logging, "
              "this will compare you with your usual month and show a likely range.")
if last_day:
    sub = f"Today is the last day of {month_name}. So far it comes to <b>{ui.money(o['spent'], None)}</b>."

with ui.band("hero_compact"):
    ui.hero("Forecast", sub)
    st.markdown(f'<p class="muted" style="max-width:60ch;margin:4px 0 0;line-height:1.55">{detail}</p>',
                unsafe_allow_html=True)

# ---------------------------------------------------------------------- this month

with ui.band("outlook", alt=True):
    ui.section(f"{month_name}, day by day",
               "Your spending so far against where you usually are by each day." if o["stage"] == "usual"
               else "Your spending this month, day by day." if last_day
               else "Your spending so far, and where your pace leads.")
    with st.container(key="tile_outlook"):
        # The figures describe the same thing the chart draws: regular spending. One-offs stand apart.
        extra = o["spent"] - o["spent_regular"]
        lbl = "Spent so far" + (", regular" if extra else "")
        figs = [f'<div class="fc-fig"><b>{ui.money(o["spent_regular"], None)}</b><span>{lbl}</span></div>']
        if last_day:
            if o["stage"] == "usual":
                figs.append(f'<div class="fc-fig"><b>{ui.money(o["usual_now"])}</b><span>A usual month</span></div>')
            else:
                since = f"since {o['first'].day} {o['first']:%b}" if o["first"].to_period("M") == o["month"] else "this month"
                figs.append(f'<div class="fc-fig"><b>{ui.money(o["daily"])}</b><span>A day, {since}</span></div>')
        elif o["stage"] == "usual":
            lo, hi = end["low"] - extra, end["high"] - extra
            rng = "" if round(lo, -2) == round(hi, -2) else f", {ui.money(lo)} to {ui.money(hi)}"
            figs.append(f'<div class="fc-fig lead"><b>{ui.money(end["mid"] - extra)}</b><span>Likely by {o["days_in_month"]} {today:%b}{rng}</span></div>')
            figs.append(f'<div class="fc-fig"><b>{ui.money(o["usual_now"])}</b><span>Usual by today</span></div>')
        else:
            figs.append(f'<div class="fc-fig lead"><b>{ui.money(end["mid"] - extra)}</b><span>By {o["days_in_month"]} {today:%b}, at this pace</span></div>')
            since = f"since {o['first'].day} {o['first']:%b}" if o["first"].to_period("M") == o["month"] else "this month"
            figs.append(f'<div class="fc-fig"><b>{ui.money(o["daily"])}</b><span>A day, {since}</span></div>')
        if extra:
            figs.append(f'<div class="fc-fig"><b>+ {ui.money(extra, None)}</b><span>One-off{"s" if len(names) != 1 else ""}: {", ".join(names[:2])}</span></div>')
        if not last_day:
            figs.append(f'<div class="fc-fig"><b>{o["days_left"]}</b><span>Day{"s" if o["days_left"] != 1 else ""} to go</span></div>')
        st.markdown(f'<div class="fc-figs">{"".join(figs)}</div>', unsafe_allow_html=True)
        ui.chart(ui.outlook_chart(o), key="fc_outlook")
        t = ui.tokens()
        legend = [f'<span><i style="background:{t["accent"]}"></i>This month</span>']
        if o["stage"] == "usual":
            legend.append(f'<span><i style="background:{ui._alpha(t["ink3"], .35)}"></i>Your usual range</span>')
        if not last_day:
            legend.append(f'<span><i style="background:{ui._alpha(t["accent"], .25)}"></i>Likely from here</span>')
        sr = f"Spent so far {ui.money(o['spent'], None)}" + ("." if last_day else f"; likely month end {ui.money(end['mid'])}.")
        st.markdown(f'<div class="fc-legend">{"".join(legend)}</div><p class="sr-only">{sr}</p>',
                    unsafe_allow_html=True)

# ---------------------------------------------------------------------- what's driving it

if o["stage"] == "usual":
    items = [c for c in o["categories"] if c["now"] > 0 or c["usual"] > 0][:6]
    with ui.band("drivers"):
        ui.section("What's driving it", f"Each category so far, with a mark where a usual {month_name} is by now.")
        rows = ui.compare_rows(items, end_day=None if last_day else f"{o['days_in_month']} {today:%b}")
        st.markdown(f'<div class="tile">{rows}</div>', unsafe_allow_html=True)

# ---------------------------------------------------------------------- next month

with ui.band("next", alt=True):
    nxt_name = f"{(o['month'] + 1).to_timestamp():%B}"
    if o["stage"] == "usual":
        n = o["next"]
        cats = sorted((c for c in o["categories"] if c["next"]["mid"] > 0), key=lambda c: -c["next"]["mid"])
        ui.section(nxt_name, "")
        st.markdown(
            f'<div class="tile"><div class="next-card"><div class="big">{ui.money(n["mid"])}</div>'
            f'<div class="range">If {nxt_name} is a typical month for you: most of your recent months came to '
            f'{ui.money(n["low"])} to {ui.money(n["high"])}.<br>'
            f'<span style="color:var(--ink3)">From your last {len(o["months"])} complete months, without one-offs.</span></div></div>'
            f'{ui.category_forecast(cats)}</div>',
            unsafe_allow_html=True)
    else:
        ui.section(nxt_name, "")
        st.markdown(f'<div class="tile"><p class="md-sub" style="margin:0">A forecast for {nxt_name} appears after '
                    f'{o["months_needed"]} more full month{"s" if o["months_needed"] != 1 else ""} of logging. '
                    f'One month on its own would only repeat itself.</p></div>', unsafe_allow_html=True)
    st.write("")
    with st.expander("How the forecast works"):
        st.markdown(
            f"- **Your usual month** comes from your last {predictor.HISTORY_MONTHS} complete months. A first month you "
            "started part-way through isn't counted, so a late start can't drag it down.\n"
            "- **The usual range** is the middle half of those months: half of them were inside it, by each day.\n"
            "- **Likely from here** is what you've spent, plus what those months usually added from this day to the end.\n"
            "- **One-off purchases** (much bigger than anything you usually spend) count in your totals but never in "
            "what's usual, so a laptop doesn't make every future month look expensive.\n"
            f"- Nothing is forecast until you've logged for {predictor.MIN_LOGGING_DAYS} days, and there's no usual "
            f"range or next month until {predictor.MIN_COMPLETE_MONTHS} complete months."
        )
