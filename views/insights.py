"""Insights: what's changed, and what's worth knowing, with nothing claimed on too little data.

The findings themselves are worked out in findings.py; this page only words and lays them out.
"""

import html

import streamlit as st

import clock
import findings
import ui

df = ui.setup()
today = clock.today()
t = ui.tokens()


def esc(text: str) -> str:
    return html.escape(str(text))


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


# ---------------------------------------------------------------------- empty / learning

days = findings.logging_days(df, today)
if days < findings.MIN_LOGGING_DAYS:
    left = findings.MIN_LOGGING_DAYS - days
    with ui.band("hero_compact"):
        if df.empty:
            ui.hero("Insights", "Log your spending for two weeks and what stands out will appear here.")
        else:
            ui.hero("Insights", f"Still learning your spending. Insights appear in <b>{plural(left, 'day')}</b>.")
            st.markdown(
                f'<div class="learn"><div class="learn-bar"><i style="--f:{days / findings.MIN_LOGGING_DAYS:.3f}"></i></div>'
                f'<p class="md-hint">{days} of {findings.MIN_LOGGING_DAYS} days logged.</p></div>', unsafe_allow_html=True)
        with st.container(horizontal_alignment="left"):
            if st.button("Add expense", type="primary", key="in_empty_add"):
                ui.add_dialog()
    st.stop()

quiet = clock.quiet_since(df.loc[df["date"] <= today, "date"].max(), today)
if quiet is not None:      # stopped logging: every category would read as "down"
    with ui.band("hero_compact"):
        ui.hero("Insights", f"You haven't logged anything since <b>{clock.short_date(quiet, today)}</b>.")
        st.markdown('<p class="md-hint">Insights compare your recent spending with what\'s usual for you. Add what '
                    'you\'ve spent since then, and they pick up again.</p>', unsafe_allow_html=True)
        with st.container(horizontal_alignment="left"):
            if st.button("Add expense", type="primary", key="in_quiet_add"):
                ui.add_dialog()
    st.stop()

# ---------------------------------------------------------------------- headline

ch = findings.changes(df, today)
if "needed" in ch:
    lead = "Here's what stands out so far."
else:
    period = ch["period"].to_timestamp()
    total = ch["total"]
    gap = total["gap"]
    close = abs(gap) < max(0.08 * total["usual"], 200)
    if ch["so_far"]:
        when = f"{period:%B} so far"
        usual = f"a usual {period:%B} by the {ui.ordinal(ch['day'])}"
        lead = (f"{when} is about the same as {usual}." if close else
                f"{when} is <b>{ui.money(abs(gap))} {'above' if gap > 0 else 'below'}</b> {usual}.")
    else:
        lead = (f"{period:%B} came to {ui.money(total['now'], None)}, " +
                ("about your usual month." if close else
                 f"<b>{ui.money(abs(gap))} {'more' if gap > 0 else 'less'}</b> than your usual month."))
    ups = [c for c in ch["categories"] if c["gap"] > 0]
    if not close and gap > 0 and ups:
        lead += f" Mostly {esc(ups[0]['category'])}."

with ui.band("hero_compact"):
    ui.hero("Insights", lead)

# ---------------------------------------------------------------------- what's changed

with ui.band("changed", alt=True):
    if "needed" in ch:
        ui.section("What's changed")
        st.markdown(f'<div class="tile in-tile"><p class="md-sub" style="margin:0">Comparisons with your usual month '
                    f'appear after {plural(ch["needed"], "more complete month")} of logging.</p></div>',
                    unsafe_allow_html=True)
    else:
        what = f"{period:%B} so far, against the same point in" if ch["so_far"] else f"{period:%B}, against"
        ui.section("What's changed", f"{what} your last {ch['months']} complete months. One-offs are left out.")
        rows = []
        for c in ch["categories"][:6]:
            up = c["gap"] > 0
            mostly = ""
            if up and c["mostly"]:
                m = c["mostly"]
                mostly = f"Mostly {esc(m['name'])}" + (f", {m['count']} times" if m["count"] > 1 else "") + ". "
            rows.append(
                f'<div class="in-row">{ui.cat_icon(c["category"], 36)}'
                f'<div><div class="in-say">{esc(c["category"])} is {"up" if up else "down"} '
                f'<span class="meter-note {("up" if up else "down") if c["usual"] else ""}">{ui.money(abs(c["gap"]))}</span></div>'
                + (f'<div class="in-why">{mostly}{ui.money(c["now"], None)}, new this month.</div></div></div>' if not c["usual"] else
                   f'<div class="in-why">{mostly}{ui.money(c["now"], None)} against a usual {ui.money(c["usual"])}'
                   f'{" by now" if ch["so_far"] else ""}.</div></div></div>'))
        body = "".join(rows) or '<p class="md-sub" style="margin:0">Every category is close to usual.</p>'
        st.markdown(f'<div class="tile in-tile">{body}</div>', unsafe_allow_html=True)

# ---------------------------------------------------------------------- worth knowing

tiles = []
for u in findings.unusual(df, today)[:3]:
    name, amount, day = esc(u["name"]), ui.money(u["amount"], None), f"{u['date'].day} {u['date']:%b}"
    if u["kind"] == "one-off":
        tiles.append(("receipt", ui.cat_color(u["category"]), f"{name}, {amount}, was a one-off",
                      f"On {day}. It counts in your totals, but comparisons leave it out so it doesn't make every "
                      "month look expensive."))
    else:
        tiles.append(("receipt", t["negative"], f"{name}, {amount}, was {u['times']:.0f}× your usual {esc(u['category'])} expense",
                      f"On {day}. A {esc(u['category'])} expense is usually about {ui.money(u['typical'])}."))

regular = findings.regular_costs(df, today)
if regular:
    lines = "<br>".join(f"<b>{esc(r['name'])}</b>, {ui.money(r['amount'])} a month, around the {ui.ordinal(r['day'])}"
                        for r in regular[:4])
    tiles.append(("repeat", t["accent"],
                  f"{plural(len(regular), 'cost')} come{'s' if len(regular) == 1 else ''} back every month",
                  f"{lines}<br>Together, {ui.money(sum(r['amount'] for r in regular))} a month."))

wk = findings.weekday_pattern(df, today)
if wk:
    tiles.append(("target", t["accent"], f"{wk['weekday']}s cost you the most",
                  f"{ui.money(wk['avg'])} on an average {wk['weekday']}, against {ui.money(wk['others'])} on other days. "
                  f"From {wk['weeks']} weeks of spending."))

often = findings.small_and_often(df, today)
if often:
    tiles.append(("spark", ui.cat_color(often["category"]), f"You spend most often on {esc(often['category'])}",
                  f"{often['count']} of your {often['of']} expenses in the last 3 months, typically "
                  f"{ui.money(often['typical'])} each. {esc(often['biggest'])} costs more in total."))

with ui.band("worth"):
    ui.section("Worth knowing", "Only what your spending shows clearly enough to say.")
    if tiles:
        spans = [6] * len(tiles)
        if len(tiles) % 2:
            spans[-1] = 12
        ui.bento([ui.insight_tile(*tile, span=s) for tile, s in zip(tiles, spans)])
    else:
        st.markdown('<div class="tile in-tile"><p class="md-sub" style="margin:0">Nothing stands out yet. '
                    'Patterns show up here as more weeks are logged.</p></div>', unsafe_allow_html=True)
