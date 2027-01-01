"""Analytics: where the money went, by period, month and category.

The centre of the page is a bar per month, stacked by category. Clicking a bar (or one
coloured part of it) opens that month below: a calendar of the days, the split by category
and every expense, focused on the category that was clicked.
"""

import html
import re

import pandas as pd
import streamlit as st

import clock
import predictor
import ui

df = ui.setup()
today = clock.today()
cur = today.to_period("M")


def _back(when: pd.Timestamp, months: int) -> pd.Timestamp:
    return when - pd.DateOffset(months=months)


# Calendar periods ending today, the same meaning "month" has on Overview and Forecast.
# Each has a start and the window it's compared with: the same span, one period earlier.
PERIODS = {
    "This month": ("month", lambda: today.replace(day=1), 1, "at this point last month"),
    "3 months": ("3m", lambda: (cur - 2).start_time, 3, "the 3 months before"),
    "6 months": ("6m", lambda: (cur - 5).start_time, 6, "the 6 months before"),
    "This year": ("year", lambda: today.replace(month=1, day=1), 12, "at this point last year"),
    "All time": ("all", lambda: None, None, ""),
}
SLUG = {name: spec[0] for name, spec in PERIODS.items()}
DEFAULT = "6 months"


# --------------------------------------------------------------- page state
# The period and the open month live in the URL, so a view can be bookmarked and survives
# moving between pages (4.1, 4.6).

def _period_changed() -> None:
    period = st.session_state.get("an_period") or DEFAULT
    st.session_state.an_period_saved = period
    st.query_params["period"] = SLUG[period]
    st.session_state.pop("an_month", None)          # re-pick the month for the new range
    st.query_params.pop("month", None)


def _open_month(month: str | None, focus: str | None = None) -> None:
    if month is None:
        st.session_state.an_month = None
        st.query_params.pop("month", None)
        return
    st.session_state.an_month = month
    st.session_state[f"an_focus_{month}"] = focus
    st.query_params["month"] = month


def _bar_clicked() -> None:
    """A click on the month chart: open that month, focused on the part that was clicked."""
    event = st.session_state.get("an_bars") or {}
    points = (event.get("selection") or {}).get("points") or []
    if not points:
        return
    p = points[0]
    month = str(pd.Timestamp(p["x"]).to_period("M"))
    cats = st.session_state.get("an_trace_cats") or []
    n = p.get("curve_number")
    cat = cats[n] if isinstance(n, int) and n < len(cats) else None
    if month == st.session_state.get("an_month") and cat == st.session_state.get(f"an_focus_{month}"):
        return
    _open_month(month, cat)


if "an_period" not in st.session_state:
    from_url = {v: k for k, v in SLUG.items()}.get(st.query_params.get("period", ""))
    st.session_state.an_period = from_url or st.session_state.get("an_period_saved") or DEFAULT

# ---------------------------------------------------------------------- hero

with ui.band("hero_compact"):
    ui.hero("Analytics", "Where your money went, month by month.")
    if df.empty:
        ui.empty("No expenses yet", "Add your first one and your charts will appear here.")
        with st.container(horizontal_alignment="left"):
            if st.button("Add expense", type="primary", key="an_empty_add"):
                ui.add_dialog()
        st.stop()
    with st.container(key="filters", horizontal_alignment="left"):
        period = st.segmented_control("Period", list(PERIODS), key="an_period", on_change=_period_changed,
                                      label_visibility="collapsed") or DEFAULT
        slug, start_fn, span, against = PERIODS[period]
        start = start_fn()
        began = df["date"].min().normalize()
        first = max(start, began) if start is not None else began     # never before you started logging

        # The dates the figures cover. When you started inside the period, say so: otherwise "6 months"
        # next to "31 Dec – 31 Dec" reads like a mistake. One day is one date, not "31 Dec – 31 Dec".
        if first >= today:
            note = f"{today.day} {today:%b %Y}"
        else:
            note = (f"{first.day} {first:%b}{'' if first.year == today.year else f' {first.year}'} – "
                    f"{today.day} {today:%b %Y}")
        if start is not None and began > start:
            note += ", since you started"
        st.markdown(f'<p class="range-note">{note}</p>', unsafe_allow_html=True)
        all_cats = df.groupby("category")["amount"].sum().sort_values(ascending=False).index.tolist()
        cats = st.pills("Categories", all_cats, default=all_cats, selection_mode="multi", key="an_cats",
                        label_visibility="collapsed") or []

dated = df[df["date"] <= today]
in_range = dated if start is None else dated[dated["date"] >= start]
view = in_range[in_range["category"].isin(cats)]
mine = dated[dated["category"].isin(cats)]          # every month, for "usual" and comparisons
one_off = predictor.one_off_mask(df)

if view.empty:
    with ui.band("none", alt=True):
        ui.empty("Nothing in this period", "Pick a longer period, or turn more categories back on.")
    st.stop()

if span:
    prev = mine[(mine["date"] >= _back(start, span)) & (mine["date"] <= _back(today, span))]
else:
    prev = mine.iloc[0:0]

# ------------------------------------------------------------------ at a glance

def _regular(rows: pd.DataFrame) -> pd.DataFrame:
    return rows[~one_off.reindex(rows.index, fill_value=False)]


def change_text(now: float, before: float, against: str) -> str:
    """'12% more than …', or in rupees once the swing is too big for a percentage to mean much."""
    if not before:
        return ""
    pct = (now - before) / before * 100
    if abs(pct) > 150:
        return f"{ui.money(abs(now - before))} {'more' if now > before else 'less'} than {against}"
    return ui.change_phrase(pct, against)


total = view["amount"].sum()
has_one_off = bool(one_off.reindex(view.index, fill_value=False).any())
change = change_text(_regular(view)["amount"].sum(), _regular(prev)["amount"].sum(), against)
if change and has_one_off:
    change = "Without one-offs, " + change
largest = view.loc[view["amount"].idxmax()]
largest_name = largest["description"] or largest["category"]
totals = view.groupby("category")["amount"].sum().sort_values(ascending=False)
top = totals.index[0]

with ui.band("glance", alt=True):
    ui.bento([
        ui.stat_tile("Total spent", ui.money(total, None),
                     f"{len(view)} expense{'s' if len(view) != 1 else ''}" + (f". {change[0].upper()}{change[1:]}." if change else "")),
        ui.stat_tile("Typical expense", ui.money(view["amount"].median()), f"Average {ui.money(view['amount'].mean())}"),
        ui.stat_tile("Largest expense", ui.money(largest["amount"], None),
                     f"{html.escape(largest_name)}, {largest['date'].day} {largest['date']:%b}"),
        ui.stat_tile("Top category", top, f"{ui.money(totals.iloc[0], None)}, {ui.share(totals.iloc[0], totals.sum())} of the total",
                     ui.cat_color(top)),
    ], cls="stats")

# --------------------------------------------------------------- month by month

months = pd.period_range(first.to_period("M"), cur, freq="M")
month_keys = {str(m) for m in months}
logged = set(dated["date"].dt.to_period("M"))
with_data = sorted(set(view["date"].dt.to_period("M")))

if "an_month" not in st.session_state:               # open the month in the URL, or the latest with spending
    wanted = st.query_params.get("month")
    st.session_state.an_month = wanted if wanted in month_keys else (str(with_data[-1]) if with_data else None)
open_month = st.session_state.an_month if st.session_state.an_month in month_keys else None
if len(months) == 1:
    open_month = str(months[0])                       # one month: no chart, straight into the month (4.8)


def usual_month(category_rows: pd.DataFrame, month: pd.Period) -> float | None:
    """Median regular spending (no one-offs) over the complete months you logged, other than `month`.
    Needs two months to mean anything."""
    rows = category_rows[~one_off.reindex(category_rows.index, fill_value=False)]
    by = rows.groupby(rows["date"].dt.to_period("M"))["amount"].sum()
    by = by.reindex(sorted(m for m in logged if m < cur and m != month), fill_value=0.0)
    return float(by.median()) if len(by) >= 2 else None


def month_summary(rows: pd.DataFrame, month: pd.Period) -> str:
    """One or two plain sentences: the total, any one-off in it, and how it compares with usual."""
    is_current = month == cur
    if rows.empty:
        return "Nothing logged this month." if month not in logged else "Nothing in the categories you picked."
    spent = rows["amount"].sum()
    out = ""
    big = rows[one_off.reindex(rows.index, fill_value=False)]
    regular = spent - big["amount"].sum()
    if len(big):
        names = [html.escape(r["description"] or r["category"]) for _, r in big.iterrows()]
        listed = names[0] if len(names) == 1 else f"{names[0]} and {len(names) - 1} more"
        out += f"Includes {listed} ({ui.money(big['amount'].sum(), None)}), a one-off."
    usual = usual_month(mine, month)
    if not usual:
        return out or "Not enough months yet to say what a usual month looks like."
    if is_current:
        usual = usual * today.day / month.days_in_month      # like with like: the same number of days
    gap = regular - usual
    lead = (" Without it, " if len(big) == 1 else " Without them, ") if len(big) else ""
    if abs(gap) < 0.05 * usual:
        tail = "about usual for this point in the month." if is_current else "about a usual month."
    else:
        tail = (f"{ui.money(abs(gap))} {'more' if gap > 0 else 'less'} than "
                f"{'usual by this point.' if is_current else 'a usual month.'}")
    return (out + lead + (tail if lead else tail[0].upper() + tail[1:])).strip()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _toggle_focus(focus_key: str, cat: str) -> None:
    st.session_state[focus_key] = None if st.session_state.get(focus_key) == cat else cat


def month_panel(month_key: str, compared: tuple[dict, str] | None = None) -> None:
    """The open month: a few figures, the days as a calendar, and the categories, each of which
    opens in place into its expenses, day by day. When the period is this one month, `compared` is
    its comparison with the period before, (notes, what they're against), so it's said here, once."""
    month = pd.Period(month_key, freq="M")
    rows = view[view["date"].dt.to_period("M") == month]
    focus_key = f"an_focus_{month_key}"
    is_current = month == cur
    with st.container(key=f"an_detail_{month_key}"):
        title = month.strftime("%B %Y") + (" so far" if is_current else "")
        st.markdown(f'<div class="md-title">{title}</div><p class="md-sub">{month_summary(rows, month)}</p>',
                    unsafe_allow_html=True)
        if rows.empty:
            return

        # The same rule as Overview's daily average: from the day you started, if that was this month.
        days_counted, since = clock.days_counted(month, df["date"].min(), today)
        per_day_label = f"A day, since {since.day} {since:%b}" if since > month.start_time else "A day, on average"
        per_day = rows.groupby(rows["date"].dt.normalize())["amount"].sum()
        big_day = per_day.idxmax()
        st.markdown(
            '<div class="md-stats">'
            f'<div class="md-stat"><b>{ui.money(rows["amount"].sum(), None)}</b><span>Spent</span></div>'
            f'<div class="md-stat"><b>{len(rows)}</b><span>{"Expense" if len(rows) == 1 else "Expenses"}</span></div>'
            f'<div class="md-stat"><b>{ui.money(rows["amount"].sum() / max(days_counted, 1))}</b><span>{per_day_label}</span></div>'
            f'<div class="md-stat"><b>{big_day.day} {big_day:%b}</b><span>Biggest day, {ui.money(per_day.max(), None)}</span></div>'
            '</div>', unsafe_allow_html=True)

        month_cats = rows.groupby("category")["amount"].sum().sort_values(ascending=False)
        focus = st.session_state.get(focus_key)
        if focus not in month_cats.index:
            focus = st.session_state[focus_key] = None
        shown = rows if not focus else rows[rows["category"] == focus]

        left, right = st.columns([1, 1.35], gap="large")
        # Its own block, so it can stay in view beside a long list of expenses (see .st-key-mdcal_).
        with left, st.container(key=f"mdcal_{month_key}", gap=None):
            label = f"{html.escape(focus)}, day by day" if focus else "Day by day"
            st.markdown(
                f'<div class="md-label">{label}</div>'
                f'{ui.month_calendar(shown, month, ui.cat_color(focus) if focus else ui.tokens()["accent"])}'
                f'<p class="md-hint">Darker days cost more. {ui.verb("Point at", "Tap")} a day for its total.</p>', unsafe_allow_html=True)
        with right:
            against_note = f'<p class="md-hint md-against">{compared[1]}</p>' if compared and compared[0] else ""
            st.markdown(f'<div class="md-label">By category</div>{against_note}', unsafe_allow_html=True)
            total, peak = float(month_cats.sum()), float(month_cats.max())
            notes = dict(compared[0]) if compared and is_current else {}
            for c, amt in month_cats.items():
                if not is_current:
                    u = usual_month(mine[mine["category"] == c], month)
                    if u and abs(amt - u) >= 0.1 * u:
                        d = amt - u
                        notes[c] = (f"{ui.money(abs(d))} {'more' if d > 0 else 'less'} than usual", "up" if d > 0 else "down")
            for c, amt in month_cats.items():
                state = "open" if c == focus else ("dim" if focus else "")
                slug = _slug(c)
                # Every category carries its expenses, folded away unless it's the open one: the same
                # page either way, so opening one only changes classes and can animate at once.
                with st.container(key=f"mdrow_{month_key.replace('-', '_')}_{slug}", gap=None):
                    st.markdown(ui.meter_row(c, amt, total, peak, notes.get(c), state, noted=bool(notes),
                                             entries=rows[rows["category"] == c]), unsafe_allow_html=True)
                    st.button(f"{'Hide' if c == focus else 'Show'} {c} expenses", key=f"mdbtn_{month_key}_{slug}",
                              on_click=_toggle_focus, args=(focus_key, c), type="tertiary")
            # Always one line here, so the panel doesn't change height when a category opens.
            hint = f"{html.escape(focus)} again to close it" if focus else "a category to see its expenses, day by day"
            st.markdown(f'<p class="md-hint">{ui.verb("Click", "Tap")} {hint}.</p>', unsafe_allow_html=True)



def period_notes(new_text: str) -> dict:
    """Each category's regular spending (no one-offs) against the same span one period earlier."""
    notes = {}
    if not (span and not prev.empty):
        return notes
    before = _regular(prev).groupby("category")["amount"].sum()
    now_reg = _regular(view).groupby("category")["amount"].sum()
    for c in totals.index:
        amt, b = float(now_reg.get(c, 0.0)), float(before.get(c, 0.0))
        if not b:
            notes[c] = (new_text, "")
            continue
        pct = (amt - b) / b * 100
        if abs(pct) < 5:
            notes[c] = ("about the same", "")
        elif abs(pct) > 150:
            notes[c] = (f"{ui.money(abs(amt - b))} {'more' if pct > 0 else 'less'}", "up" if pct > 0 else "down")
        else:
            notes[c] = (f"{abs(pct):.0f}% {'more' if pct > 0 else 'less'}", "up" if pct > 0 else "down")
    return notes


compared_with = f"Compared with {against}" + (", leaving out one-offs." if has_one_off else ".")
one_month = len(months) == 1       # the month panel is the whole view: its categories are the period's

with ui.band("months"):
    if len(months) > 1:
        ui.section("Month by month", f"{ui.verb('Click', 'Tap')} a month, or one colour in it, to open it.")
        fig, trace_cats = ui.month_bars(view, months, logged, one_off,
                                        pd.Period(open_month, freq="M") if open_month else None)
        st.session_state.an_trace_cats = trace_cats
        with st.container(key="tile_months"):
            st.plotly_chart(fig, key="an_bars", on_select=_bar_clicked, selection_mode="points", width="stretch",
                            config={"displayModeBar": False, "scrollZoom": False, "doubleClick": False, "showTips": False})
            by_month = view.groupby(view["date"].dt.to_period("M"))["amount"].sum()
            summary = "; ".join(f"{m.strftime('%B %Y')}: {ui.money(by_month.get(m, 0), None) if m in logged else 'nothing logged'}" for m in months)
            note = ""
            big = view[one_off.reindex(view.index, fill_value=False)]
            if len(big):
                note = (f'<p class="md-oneoff"><i style="--c:{ui.cat_color(big.iloc[0]["category"])}"></i>'
                        f'One-off purchases are striped, so the rest of your spending stays easy to compare.</p>')
            st.markdown(f'{note}<p class="sr-only">Spending by month. {html.escape(summary)}.</p>', unsafe_allow_html=True)
    if open_month:
        month_panel(open_month, (period_notes("new this month"), compared_with) if one_month else None)

# ---------------------------------------------------------------- categories

# Over one month this would repeat the month panel's split above, so it's only for longer periods.
if not one_month:
    with ui.band("cats", alt=True):
        notes = period_notes("new this period")
        ui.section("By category", compared_with if notes else "How the total splits across what you buy.")
        st.markdown(f'<div class="tile">{ui.meters(totals, notes)}</div>', unsafe_allow_html=True)

# ------------------------------------------------------------------ payments

with ui.band("pay"):
    methods = view.groupby("payment_method")["amount"].sum().sort_values(ascending=False)
    lead = methods.index[0]
    ui.section("How you pay", f"{html.escape(str(lead))} covers {ui.share(methods.iloc[0], methods.sum())} of what you spent."
               if len(methods) > 1 else f"Everything went on {html.escape(str(lead))}.")
    st.markdown(ui.pay_cards(view, months), unsafe_allow_html=True)
