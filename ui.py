"""Shared design system for the Smart Expense Tracker.

Modelled on the layout language of Apple's product pages: a thin translucent
navigation bar, centred headlines, full-width bands that alternate white and
light grey, and "bento" grids of rounded tiles. Everything visual lives here:
theme tokens, global CSS, navigation, dialogs, components and chart styling.
"""

from __future__ import annotations

import functools
import html
import json
import logging
import math
import re
import secrets
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

import auth
import clock
import db

CATEGORIES = db.CATEGORIES
PAYMENT_METHODS = db.PAYMENT_METHODS

NAV = [
    ("views/overview.py", "Overview", ":material/space_dashboard:"),
    ("views/analytics.py", "Analytics", ":material/donut_large:"),
    ("views/forecast.py", "Forecast", ":material/timeline:"),
    ("views/insights.py", "Insights", ":material/auto_awesome:"),
]

# ---------------------------------------------------------------- theme tokens

THEMES = {
    "light": {
        "bg": "#ffffff",     # plain band
        "alt": "#f5f5f7",    # alternate band
        "tile": "#ffffff",   # tile on an alternate band (tiles on plain bands use alt)
        "ink": "#1d1d1f",
        "ink2": "#6e6e73",
        "ink3": "#6e6e73",   # was #86868b: 3.3:1 on the grey cards, too faint to read; now 4.7:1
        "edge": "#86868b",   # the edge of a field or checkbox: 3:1 is enough for a boundary
        "hair": "#d2d2d7",
        "accent": "#0071e3",
        "link": "#0066cc",
        "positive": "#1f7a35",   # was #248a3d: 4.0:1 on the cards; now 5:1
        "negative": "#e30000",
        "nav": "rgba(251,251,253,.80)",
        "grid": "rgba(0,0,0,.06)",
        "hover_bg": "#1d1d1f",   # tooltip: dark card on light pages
        "tip_ink": "#f5f5f7",
        "tip_sub": "#a1a1a6",
        "card": "#f5f5f7",       # cards and grouped lists on the page
        "on_accent": "#ffffff",  # text on the accent
        "accent_hover": "#0077ed",
        "shadow_lift": "0 1px 3px rgba(0,0,0,.12), 0 4px 12px rgba(0,0,0,.06)",
        "shadow_float": "0 30px 90px rgba(0,0,0,.28)",
        "shadow_menu": "0 12px 40px rgba(0,0,0,.14)",
        "shadow_tip": "drop-shadow(0 10px 24px rgba(0,0,0,.22)) drop-shadow(0 1px 2px rgba(0,0,0,.12))",
    },
    "dark": {
        "bg": "#000000",
        "alt": "#161617",
        "tile": "#1d1d1f",
        "ink": "#f5f5f7",
        "ink2": "#a1a1a6",
        "ink3": "#86868b",
        "edge": "#86868b",
        "hair": "#424245",
        "accent": "#0071e3",
        "link": "#2997ff",
        "positive": "#30d158",
        "negative": "#ff453a",
        "nav": "rgba(22,22,23,.80)",
        "grid": "rgba(255,255,255,.08)",
        "hover_bg": "#f5f5f7",   # tooltip: light card on dark pages
        "tip_ink": "#1d1d1f",
        "tip_sub": "#6e6e73",
        "card": "#1d1d1f",
        "on_accent": "#ffffff",
        "accent_hover": "#0077ed",
        "shadow_lift": "0 1px 2px rgba(0,0,0,.5)",
        "shadow_float": "0 30px 90px rgba(0,0,0,.6)",
        "shadow_menu": "0 12px 40px rgba(0,0,0,.5)",
        "shadow_tip": "drop-shadow(0 10px 24px rgba(0,0,0,.5))",
    },
}

# Category colours follow the Apple system palette (light, dark variants), one hue each. With this
# many, a chart shows the biggest few and puts the rest together (top_categories); lists show every
# category, each with its icon, so no colour has to be told apart on its own.
CATEGORY_STYLE = {
    "Food & Drinks": {"light": "#ff9500", "dark": "#ff9f0a", "icon": "fork"},
    "Groceries": {"light": "#34c759", "dark": "#30d158", "icon": "basket"},
    "Transport": {"light": "#007aff", "dark": "#0a84ff", "icon": "car"},
    "Shopping": {"light": "#30b0c7", "dark": "#40c8e0", "icon": "bag"},
    "Bills & Utilities": {"light": "#ffcc00", "dark": "#ffd60a", "icon": "bolt"},
    "Rent & Housing": {"light": "#a2845e", "dark": "#ac8e68", "icon": "home"},
    "EMIs & Loans": {"light": "#ff3b30", "dark": "#ff453a", "icon": "calendar"},
    "Health": {"light": "#ff2d55", "dark": "#ff375f", "icon": "heart"},
    "Entertainment": {"light": "#af52de", "dark": "#bf5af2", "icon": "ticket"},
    "Travel": {"light": "#32ade6", "dark": "#64d2ff", "icon": "plane"},
    "Education": {"light": "#00c7be", "dark": "#63e6e2", "icon": "cap"},
    "Services": {"light": "#5856d6", "dark": "#5e5ce6", "icon": "wrench"},
    "Other": {"light": "#8e8e93", "dark": "#98989d", "icon": "dots"},
}

ICONS = {
    "fork": '<path d="M7 3v8a2 2 0 0 0 2 2v8M11 3v8M9 3v6M17 21V3c-2 1-3 3.5-3 7h3"/>',
    "bag": '<path d="M5 8h14l-1 12H6L5 8Z"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/>',
    "ticket": '<path d="M4 7h16v3a2 2 0 0 0 0 4v3H4v-3a2 2 0 0 0 0-4V7Z"/><path d="M14 7v10" stroke-dasharray="2 2"/>',
    "car": '<path d="M5 16V11l2-5h10l2 5v5"/><path d="M4 16h16v2H4z"/><circle cx="8" cy="13" r=".8"/><circle cx="16" cy="13" r=".8"/>',
    "bolt": '<path d="M13 3 5 14h6l-1 7 8-11h-6l1-7Z"/>',
    "basket": '<path d="M3.5 10h17l-1.6 8.4a2 2 0 0 1-2 1.6H7.1a2 2 0 0 1-2-1.6L3.5 10Z"/><path d="M8 10l3.5-6M16 10l-3.5-6M9.5 13.5v3M14.5 13.5v3"/>',
    "home": '<path d="M4 10.5 12 4l8 6.5"/><path d="M6 9v11h12V9"/><path d="M10 20v-6h4v6"/>',
    "calendar": '<rect x="3.5" y="5" width="17" height="15" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4M8 14.5h.01M12 14.5h.01M16 14.5h.01"/>',
    "heart": '<path d="M12 20s-7.5-4.6-7.5-10.2A4.3 4.3 0 0 1 12 7.2a4.3 4.3 0 0 1 7.5 2.6C19.5 15.4 12 20 12 20Z"/>',
    "plane": '<path d="M17.8 19.2 16 11l3.5-3.5C21 6 21.5 4 21 3c-1-.5-3 0-4.5 1.5L13 8 4.8 6.2c-.5-.1-.9.1-1.1.5l-.3.5c-.2.5-.1 1 .3 1.3L9 12l-2 3H4l-1 1 3 2 2 3 1-1v-3l3-2 3.5 5.3c.3.4.8.5 1.3.3l.5-.2c.4-.3.6-.7.5-1.2z"/>',
    "cap": '<path d="M2.5 9.5 12 5l9.5 4.5L12 14 2.5 9.5Z"/><path d="M6.5 11.6V16c0 1.4 2.5 2.8 5.5 2.8s5.5-1.4 5.5-2.8v-4.4M21.5 9.5v5"/>',
    "wrench": '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>',
    "dots": '<circle cx="6" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="18" cy="12" r="1"/>',
    "spark": '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6"/>',
    "trend_up": '<path d="M4 16l6-6 4 4 6-6"/><path d="M15 8h5v5"/>',
    "trend_down": '<path d="M4 8l6 6 4-4 6 6"/><path d="M15 16h5v-5"/>',
    "receipt": '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3Z"/><path d="M9 8h6M9 12h6"/>',
    "target": '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/><circle cx="12" cy="12" r=".8"/>',
    "repeat": '<path d="M17 2l3 3-3 3"/><path d="M4 11V9a4 4 0 0 1 4-4h12"/><path d="M7 22l-3-3 3-3"/><path d="M20 13v2a4 4 0 0 1-4 4H4"/>',
    "phone": '<rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18.5h2"/>',
    "card": '<rect x="2.5" y="5.5" width="19" height="13" rx="2.5"/><path d="M2.5 10h19M6 15h4"/>',
    "cash": '<rect x="2.5" y="6.5" width="19" height="11" rx="2"/><circle cx="12" cy="12" r="2.4"/><path d="M6 9.5v5M18 9.5v5"/>',
    "bank": '<path d="M3 9.5 12 4l9 5.5"/><path d="M5 10v7M9.7 10v7M14.3 10v7M19 10v7"/><path d="M3.5 20h17"/>',
    "chevron": '<path d="m9 6 6 6-6 6"/>',
    "key": '<circle cx="7.5" cy="15.5" r="4.5"/><path d="M10.7 12.3 20 3M16.5 6.5l3 3M13.8 9.2l2.3 2.3"/>',
    "mail": '<rect x="3" y="5.5" width="18" height="13" rx="2.5"/><path d="m3.8 7 8.2 6 8.2-6"/>',
    "clock": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
}

# How you pay: Apple system colours again, one per method.
PAYMENT_STYLE = {
    "UPI": {"light": "#34c759", "dark": "#30d158", "icon": "phone"},
    "Card": {"light": "#007aff", "dark": "#0a84ff", "icon": "card"},
    "Cash": {"light": "#ff9500", "dark": "#ff9f0a", "icon": "cash"},
    "Net Banking": {"light": "#5856d6", "dark": "#5e5ce6", "icon": "bank"},
}


THEME_COOKIE = "ledger_theme"      # light or dark, once you've picked one with the button in the bar


def theme_name() -> str:
    """The theme you picked (kept in a cookie, so a reload keeps it), else your device's."""
    if "theme" not in st.session_state:
        try:
            saved = st.context.cookies.get(THEME_COOKIE)
        except Exception:
            saved = None
        if saved in THEMES:
            st.session_state.theme = saved
        else:
            try:
                st.session_state.theme = st.context.theme.type or "light"
            except Exception:
                st.session_state.theme = "light"
    return st.session_state.theme


def tokens() -> dict:
    return THEMES[theme_name()]


def cat_color(category: str) -> str:
    return CATEGORY_STYLE.get(category, CATEGORY_STYLE["Other"])[theme_name()]


def icon(name: str, size: int = 18, stroke: float = 1.8) -> str:
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</svg>'
    )


# Ledger's mark: an L whose foot is ruled twice, the way a ledger marks a total.
# The same drawing is the browser tab's icon and the logo, so the brand reads the same in both places.
_MARK = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"{attrs}>'
         '<rect x="1" y="1" width="22" height="22" rx="6.5" {bg}/>'
         '<g {fg}><rect x="6.75" y="4.8" width="2.8" height="11.5" rx="1.4"/><rect x="6.75" y="13.5" width="10.5" height="2.8" rx="1.4"/>'
         '<rect x="10.75" y="17.6" width="6.5" height="1.7" rx=".85"/></g></svg>')
# The tab can't read the page's colours, so the icon carries them: the accent, with white lines.
FAVICON = _MARK.format(attrs="", bg=f'fill="{THEMES["light"]["accent"]}"', fg='fill="#ffffff"')


def brand_mark(size: int = 20) -> str:
    """The mark in the page, in the theme's accent."""
    return _MARK.format(attrs=f' width="{size}" height="{size}" class="brand-mark" aria-hidden="true"',
                        bg='style="fill:var(--accent)"', fg='style="fill:var(--on-accent)"')


def cat_icon(category: str, size: int = 36) -> str:
    color = cat_color(category)
    name = CATEGORY_STYLE.get(category, CATEGORY_STYLE["Other"])["icon"]
    return (
        f'<span class="cat-icon" style="--c:{color};width:{size}px;height:{size}px">'
        f'{icon(name, int(size * 0.5), 2)}</span>'
    )


# ---------------------------------------------------------------------- data

_MD_SPECIAL = str.maketrans({c: "\\" + c for c in "\\`*_{}[]()#+-.!|~<>$:"})


def plain(text: str) -> str:
    """Text for a button label, tooltip or toast, where Streamlit reads Markdown: shown as typed, so a
    description like "![x](https://...)" can't pull in an image from somewhere else."""
    return str(text).translate(_MD_SPECIAL)


def parse_rupees(text) -> int | None:
    """An amount typed into a filter, in paise: "1,850", "₹500", "99.5". None when empty or not an amount."""
    t = str(text or "").replace(",", "").replace("₹", "").replace(" ", "").strip()
    if not t:
        return None
    try:
        value = Decimal(t)
    except InvalidOperation:
        return None
    if not value.is_finite() or value < 0:
        return None
    return int((value * 100).to_integral_value(ROUND_HALF_UP))


def match_expenses(frame: pd.DataFrame, query: str = "", categories=(), methods=(),
                   min_paise: int | None = None, max_paise: int | None = None, start=None, end=None) -> pd.DataFrame:
    """The rows a search and filters leave. Every word typed must appear in the description or the
    category, in any case; a filter left empty lets everything through."""
    keep = pd.Series(True, index=frame.index)
    words = str(query or "").lower().split()
    if words:
        text = (frame["description"].fillna("").astype(str) + " " + frame["category"].fillna("").astype(str)).str.lower()
        for word in words:
            keep &= text.str.contains(word, regex=False)
    if categories:
        keep &= frame["category"].isin(list(categories))
    if methods:
        keep &= frame["payment_method"].isin(list(methods))
    if min_paise is not None:
        keep &= frame["paise"] >= min_paise
    if max_paise is not None:
        keep &= frame["paise"] <= max_paise
    day = frame["date"].dt.normalize()
    if start is not None:
        keep &= day >= pd.Timestamp(start)
    if end is not None:
        keep &= day <= pd.Timestamp(end)
    return frame[keep]


def user() -> dict:
    """The signed-in user (set by auth.require_user at the top of every run)."""
    return st.session_state["_user"]


def load_expenses(user_id: int | None = None) -> pd.DataFrame:
    """This user's expenses, read fresh every run so all pages always agree."""
    return db.list_expenses(user()["id"] if user_id is None else user_id)


def indian_grouping() -> bool:
    """Always lakh/crore grouping: ₹1,85,000, ₹1.5L. Every amount in Ledger is in rupees, and rupees are
    written that way whatever the browser's language. Following the browser showed "₹185,000" to the
    many people in India whose browser is set to English (US)."""
    return True


def _group(digits: str, indian: bool) -> str:
    if not indian or len(digits) <= 3:
        return f"{int(digits):,}"
    head, groups = digits[:-3], [digits[-3:]]
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ",".join(([head] if head else []) + groups)


def money(value: float, decimals: int | None = 0, indian: bool | None = None) -> str:
    """₹ with lakh/crore grouping: ₹12,34,567.

    decimals=None is for real amounts (an expense, or a total of them): paise show only when there
    are some, ₹800 but ₹812.50, so a total matches the expenses it adds up. The default, whole
    rupees, is for estimates and averages, but it never shows ₹0 for an amount that isn't zero:
    ₹0.40 stays ₹0.40."""
    if indian is None:
        indian = indian_grouping()
    if decimals is None:
        decimals = 0 if round(abs(value) * 100) % 100 == 0 else 2
    elif decimals == 0 and round(abs(value) * 100) and round(abs(value)) == 0:
        decimals = 2
    text = f"{abs(value):.{decimals}f}"
    whole, _, frac = text.partition(".")
    return f"{'-' if value < 0 else ''}₹{_group(whole, indian)}{'.' + frac if frac else ''}"


def one_offs_phrase(names: list[str], total: float) -> str:
    """The one-offs in a total, counted right: "Laptop (₹85,000), a one-off", "Laptop and Flight
    (₹1,10,000), both one-offs", "Laptop and 2 more (₹1,40,000), all one-offs". Names arrive escaped."""
    if len(names) == 1:
        return f"{names[0]} ({money(total, None)}), a one-off"
    if len(names) == 2:
        return f"{names[0]} and {names[1]} ({money(total, None)}), both one-offs"
    return f"{names[0]} and {len(names) - 1} more ({money(total, None)}), all one-offs"


def short_money(value: float, indian: bool | None = None) -> str:
    """Compact amounts for chart axes: ₹500, ₹12K, ₹1.5L, ₹2Cr (India) or ₹1.5M, ₹2B."""
    if indian is None:
        indian = indian_grouping()
    steps = [(1e7, "Cr"), (1e5, "L"), (1e3, "K")] if indian else [(1e9, "B"), (1e6, "M"), (1e3, "K")]
    for size, suffix in steps:
        if abs(value) >= size:
            return f"₹{value / size:.1f}".rstrip("0").rstrip(".") + suffix
    return f"₹{value:.0f}"


def money_axis(fig: go.Figure, axis: str, top: float) -> None:
    """Round-number ticks with compact ₹ labels on the "x" or "y" axis, up to `top`."""
    if not top or top <= 0 or not math.isfinite(top):
        return
    raw = top / 4
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    vals = [i * step for i in range(int(top // step) + 2)]
    update = fig.update_xaxes if axis == "x" else fig.update_yaxes
    update(tickvals=vals, ticktext=[short_money(v) for v in vals], tickprefix="", range=[0, vals[-1] * 1.02])


def latest_month(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.Timestamp | None]:
    """Rows from the current month, or the most recent month that has data."""
    today = clock.today()
    this = df[(df["date"].dt.year == today.year) & (df["date"].dt.month == today.month)]
    if not this.empty or df.dropna(subset=["date"]).empty:
        return this, today
    last = df["date"].max()
    return df[(df["date"].dt.year == last.year) & (df["date"].dt.month == last.month)], last


# ----------------------------------------------------------------------- CSS

def inject_css() -> None:
    t = tokens()
    st.markdown(
        f"""
<style>
/* Hallmark · redesign: full · scope: app · shape: app screen, one 1072px column · theme: brand (Apple, kept: SF, #0071e3, light and dark) · nav: top bar, wordmark then links left, actions right · signature: the month's total in the page head */
/* critique: before, a centred apple.com marketing stack with three left edges, grey full-bleed bands, headings ending in full stops and content hidden until scrolled to; now every page shares one left edge, title and actions sit on one row, cards sit on white, and nothing moves until you act */
/* waive 7b: pure white is the kept Apple base for the light theme, the look the user asked to keep */
/* answered 29: the translucent top bar is Apple's own bar material, kept brand. F5: the coin marks the one recovery action on sign-in. F7: round ends on data bars are bar caps, not boxes. F24: the popover keeps its hairline so it stays edged on the dark theme */
:root {{
  --bg:{t['bg']}; --alt:{t['alt']}; --tile:{t['tile']};
  --ink:{t['ink']}; --ink2:{t['ink2']}; --ink3:{t['ink3']}; --edge:{t['edge']}; --hair:{t['hair']};
  --accent:{t['accent']}; --link:{t['link']}; --positive:{t['positive']}; --negative:{t['negative']};
  --nav:{t['nav']}; --card:{t['card']}; --on-accent:{t['on_accent']}; --accent-hover:{t['accent_hover']};
  --shadow-lift:{t['shadow_lift']}; --shadow-float:{t['shadow_float']};
  --shadow-menu:{t['shadow_menu']}; --shadow-tip:{t['shadow_tip']};
  --icon-font: "Material Symbols Rounded";
  --wrap: 1072px;      /* the one column every page, and the top bar, line up on */
  --gutter: 24px;
  --text: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", Helvetica, Arial, sans-serif;
  --display: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Helvetica Neue", Helvetica, Arial, sans-serif;
  --ease: cubic-bezier(.28,.11,.32,1);
  color-scheme: {theme_name()};
}}

/* ---------- canvas ---------- */
html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {{ background: var(--bg) !important; color: var(--ink); }}
html, body {{ overflow-x: clip; }}
.stApp {{ font-family: var(--text) !important; -webkit-font-smoothing: antialiased; }}
.stApp p, .stApp label, .stApp span, .stApp div, .stApp button, .stApp input, .stApp a,
[data-testid="stDialog"] :is(p, label, span, div, button, input, h2), [data-baseweb="popover"] :is(li, div, span) {{ font-family: var(--text); }}
.stApp [data-testid="stIconMaterial"], [data-testid="stDialog"] [data-testid="stIconMaterial"] {{ font-family: var(--icon-font) !important; }}
[data-testid="stMarkdownContainer"] p {{ color: var(--ink); }}

header[data-testid="stHeader"] {{ display: none !important; }}
[data-testid="stDecoration"], #MainMenu, [data-testid="stMainMenu"], [data-testid="stAppDeployButton"],
[data-testid="stToolbar"], [data-testid="stStatusWidget"], footer {{ display:none !important; }}
.block-container {{ max-width: calc(var(--wrap) + 2 * var(--gutter)) !important; padding: 48px var(--gutter) 72px !important; }}
/* phones: 16px edges, the usual phone margin and the one Streamlit first paints with, so the page
   doesn't slide sideways when these styles arrive */
@media (max-width: 640px) {{ :root {{ --gutter: 16px; }} }}
/* Streamlit pulls every markdown block up 16px to cancel a closing paragraph's margin, which
   swallows the gap under blocks that end in a card or a heading. Drop both, so every block
   sits on the same 16px rhythm whatever it ends with. */
[data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}
[data-testid="stMarkdownContainer"] > p:last-child {{ margin-bottom: 0 !important; }}
.block-container > [data-testid="stVerticalBlock"] {{ gap: 0 !important; }}
/* Streamlit lets the page itself take focus, so arrow keys scroll it: show when it has */
[data-testid="stMain"]:focus-visible {{ outline: 2px solid var(--accent); outline-offset: -2px; }}
[data-testid="stMain"] {{ scroll-padding-top: 60px; }}   /* focus never lands under the top bar */
[data-testid="stElementContainer"]:has(> [data-testid="stMarkdown"] style) {{ display: none; }}

/* ---------- sections: one left-aligned column, separated by space (an app, not a brochure) ---------- */
[class*="st-key-band_"] {{ padding: 0 0 56px !important; gap: 16px !important; position: relative; }}
[class*="st-key-band_plain_hero"] {{ padding: 40px 0 32px !important; }}

/* ---------- type ---------- */
.hero {{ text-align: left; max-width: none; margin: 0; min-width: 0; }}
.hero-kicker {{ display: block; font-size: 15px; font-weight: 500; color: var(--ink2); margin: 0 0 8px !important; }}
.hero-title {{ font-family: var(--display) !important; font-size: clamp(30px, 3.4vw, 40px); line-height: 1.1; font-weight: 600;
  letter-spacing: -.012em; color: var(--ink); margin: 0; padding: 0 !important; overflow-wrap: break-word; min-width: 0; text-wrap: balance; }}
.hero-sub {{ font-family: var(--text); font-size: 19px !important; line-height: 1.45; font-weight: 400;
  color: var(--ink2) !important; margin: 8px 0 0 !important; max-width: 60ch; }}
.hero-sub b {{ color: var(--ink); font-weight: 600; font-variant-numeric: tabular-nums; }}
.sec-head {{ text-align: left; margin: 0; max-width: none; min-width: 0; }}
.sec-title {{ font-family: var(--display) !important; font-size: 24px; line-height: 1.2; font-weight: 600;
  letter-spacing: -.01em; color: var(--ink); margin: 0; padding: 0 !important; overflow-wrap: break-word; min-width: 0; text-wrap: balance; }}
.sec-sub {{ font-size: 15px !important; color: var(--ink2) !important; margin: 4px 0 0 !important; line-height: 1.45; max-width: 70ch; }}
.muted, [data-testid="stMarkdownContainer"] .muted {{ color: var(--ink2) !important; }}
.num {{ font-variant-numeric: tabular-nums; }}

/* ---------- bento tiles ---------- */
.bento {{ display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); gap: 16px; }}
.bento + .bento {{ margin-top: 0; }}
.tile, [class*="st-key-tile"] {{
  background: var(--card) !important; border-radius: 20px !important; padding: 24px !important; min-width: 0; position: relative;
}}
[class*="st-key-tile"] {{ padding: 24px 24px 16px !important; }}
.tile-label {{ font-size: 15px; font-weight: 500; color: var(--ink2); display:flex; gap: 8px; align-items: center; }}
.tile:has(> .tile-value) {{ container-type: inline-size; }}
/* Amounts shrink to fit their tile instead of being cut off: ₹1,25,580 must be read in full. */
.tile-value {{ font-family: var(--display); font-size: min(34px, calc(100cqi / (var(--n, 6) * .6))); line-height: 1.1; font-weight: 600; letter-spacing: -.01em; color: var(--ink);
  margin-top: 8px; font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.tile-value.word {{ font-size: 28px; white-space: normal; line-height: 1.15; }}
.tile-foot {{ font-size: 14px; color: var(--ink2); margin-top: 8px; line-height: 1.4; }}
.tile-title {{ font-family: var(--display); font-size: 24px; font-weight: 600; letter-spacing: .009em; line-height: 1.17; color: var(--ink); margin-top: 20px; }}
.tile-body {{ font-size: 17px; color: var(--ink2); margin-top: 8px; line-height: 1.47; letter-spacing: -.022em; }}
.tile-body b {{ color: var(--ink); font-weight: 600; }}
.s12 {{ grid-column: span 12; }} .s8 {{ grid-column: span 8; }} .s6 {{ grid-column: span 6; }}
.s4 {{ grid-column: span 4; }} .s3 {{ grid-column: span 3; }}

.chip {{ display:inline-flex; align-items:center; gap:4px; padding: 4px 12px; border-radius: 999px; font-size: 14px; font-weight: 600; }}
.chip.up {{ color: var(--negative); background: color-mix(in srgb, var(--negative) 10%, transparent); }}
.chip.down {{ color: var(--positive); background: color-mix(in srgb, var(--positive) 10%, transparent); }}
.chip.neutral {{ color: var(--ink2); background: var(--alt); }}
.tag {{ display:inline-block; padding: 1px 8px; border-radius: 999px; font-size: 12px; font-weight: 600; color: var(--ink2);
  border: 1px solid var(--hair); margin-left: 8px; vertical-align: 1px; }}
.dot {{ width:8px; height:8px; border-radius:50%; display:inline-block; }}
.cat-icon {{ display:inline-flex; align-items:center; justify-content:center; border-radius: 50%; flex-shrink:0; color: var(--c);
  background: color-mix(in srgb, var(--c) 14%, transparent); }}

/* category strip */
.strip {{ display:flex; height: 12px; gap: 4px; margin: 24px 0 16px; border-radius: 999px; overflow: hidden; }}
.strip span {{ height:100%; min-width: 4px; background: var(--c); transform-origin: left; }}
.legend {{ display:flex; flex-wrap:wrap; gap: 8px 24px; font-size: 14px; color: var(--ink2); }}
.legend b {{ color: var(--ink); font-weight: 600; margin-left: 4px; }}
.legend .dot {{ margin-right: 8px; }}

/* transactions: a plain spec-sheet list */
.tx-list {{ max-width: none; margin: 0; }}
.st-key-txlist {{ max-width: none; margin: 0; width: 100%; background: var(--card); border-radius: 20px; padding: 4px 20px 8px !important; }}
.st-key-txlist [class*="st-key-txrow_"]:last-child {{ border-bottom: none; }}
.st-key-txlist .tx-group {{ border-bottom: 1px solid var(--hair); }}
[class*="st-key-txrow_"] {{ border-bottom: 1px solid var(--hair); flex-wrap: nowrap !important; transition: background-color .25s var(--ease), opacity 1s var(--ease), transform 1s var(--ease); }}
[class*="st-key-txrow_"]:hover {{ background: color-mix(in srgb, var(--ink) 3%, transparent); }}
[class*="st-key-txrow_"] {{ cursor: pointer; position: relative; }}   /* a click or tap opens Edit (fx script) */
[class*="st-key-txrow_"] > div:first-child {{ flex: 1 1 auto; min-width: 0; }}
[class*="st-key-txrow_"] .tx {{ border-bottom: none; }}
.st-key-txlist [data-testid="stElementContainer"], .st-key-txlist [data-testid="stMarkdownContainer"], .st-key-txlist [data-testid="stMarkdown"],
.st-key-undo_bar [data-testid="stElementContainer"], .st-key-undo_bar [data-testid="stMarkdownContainer"] {{ margin: 0 !important; }}
[class*="st-key-txrow_"] .tx:hover {{ background: transparent; }}
.tx-when {{ display: none; }}
/* edit and delete: quiet circles, always faintly there so you can see expenses can be changed,
   full strength when you point at the row, blue / red when you point at them */
[class*="st-key-txdel_"] button, [class*="st-key-txedit_"] button {{
  width: 36px; height: 36px; min-height: 36px !important; padding: 0 !important; margin-left: 4px; border-radius: 50% !important;
  opacity: .4; transition: opacity .2s var(--ease), background .2s !important;
}}
[class*="st-key-txedit_"] button {{ margin-left: 12px; }}
[class*="st-key-txdel_"] button span, [class*="st-key-txedit_"] button span {{ color: var(--ink3) !important; font-size: 20px !important; }}
[class*="st-key-txrow_"]:hover :is([class*="st-key-txdel_"], [class*="st-key-txedit_"]) button,
:is([class*="st-key-txdel_"], [class*="st-key-txedit_"]) button:focus-visible {{ opacity: 1; }}
[class*="st-key-txedit_"] button:hover {{ background: color-mix(in srgb, var(--accent) 12%, transparent) !important; }}
[class*="st-key-txedit_"] button:hover span {{ color: var(--accent) !important; }}
[class*="st-key-txdel_"] button:hover {{ background: color-mix(in srgb, var(--negative) 12%, transparent) !important; }}
[class*="st-key-txdel_"] button:hover span {{ color: var(--negative) !important; }}
/* Touch screens: tapping the row opens Edit, with Delete inside, so the two buttons leave the row
   (more room for the name) but stay reachable for screen readers and keyboards. */
@media (hover: none) {{
  :is([class*="st-key-txdel_"], [class*="st-key-txedit_"]):not(:focus-within) {{
    position: absolute !important; width: 1px !important; height: 1px !important; overflow: hidden !important;
    clip-path: inset(50%); white-space: nowrap; }}
}}
.st-key-edit_delete_row {{ margin-top: 4px; }}
.st-key-edit_delete_row button :is(p, span) {{ color: var(--negative) !important; }}

/* delete confirmation */
.del-card {{ background: var(--alt); border-radius: 18px; padding: 4px 20px; margin: 4px 0 12px; }}
.del-card .tx {{ border-bottom: none; }}
.del-card .tx-when {{ display: inline; margin-left: 8px; color: var(--ink2); }}
.del-note {{ font-size: 15px; color: var(--ink2) !important; margin: 0 0 20px !important; }}
.st-key-del_actions .st-key-del_confirm button, .st-key-del_actions .st-key-del_confirm button[data-testid="stBaseButton-primary"] {{ background: var(--negative) !important; border-color: var(--negative) !important; }}
.st-key-del_actions .st-key-del_confirm button:hover, .st-key-del_actions .st-key-del_confirm button[data-testid="stBaseButton-primary"]:hover {{ filter: brightness(1.08); background: var(--negative) !important; }}
.st-key-del_actions .st-key-del_cancel button, .st-key-del_actions .st-key-del_cancel button[data-testid] {{ color: var(--ink) !important; border-color: var(--hair) !important; }}
.st-key-del_cancel button :is(p, span) {{ color: var(--ink) !important; }}
.st-key-del_cancel button:hover {{ background: var(--alt) !important; color: var(--ink) !important; }}
.st-key-del_cancel button:hover :is(p, span) {{ color: var(--ink) !important; }}

/* undo bar after a delete */
.st-key-undo_bar {{ margin: 0 0 8px; width: 100%; background: var(--ink); border-radius: 14px; padding: 8px 8px 8px 20px !important;
  animation: rise .5s var(--ease) both; flex-wrap: nowrap !important; }}
.st-key-undo_bar > div:first-child {{ flex: 1 1 auto; }}
.undo-text {{ margin: 0 !important; color: var(--bg) !important; font-size: 15px; line-height: 36px; }}
.st-key-undo_bar > div {{ align-self: center; }}
.undo-text b {{ font-weight: 600; }}
:is(.st-key-undo_delete, .st-key-undo_edit, .st-key-undo_move) button :is(p, span) {{ color: var(--link) !important; font-weight: 600 !important; }}
.st-key-undo_bar .stButton > button {{ padding: 4px 12px !important; }}
.st-key-undo_bar .stButton > button:hover {{ background: transparent !important; }}
.st-key-undo_dismiss button span {{ color: var(--bg) !important; opacity: .7; font-size: 18px !important; }}
.tx-group {{ font-size: 14px; font-weight: 600; color: var(--ink2); padding: 28px 0 8px; border-bottom: 1px solid var(--hair); }}
.tx {{ display:flex; align-items:center; gap: 16px; padding: 16px 0; border-bottom: 1px solid var(--hair); }}
.tx-main {{ flex:1; min-width:0; }}
.tx-title {{ font-size: 17px; font-weight: 600; color: var(--ink); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; letter-spacing: -.022em; }}
.tx-meta {{ font-size: 14px; color: var(--ink2); margin-top: 2px; display:flex; align-items:center; min-width:0; white-space:nowrap; }}
.tx-cat {{ min-width:0; overflow:hidden; text-overflow:ellipsis; }}   /* on a phone the category gives way, the payment label stays whole */
.tx-meta .tag, .tx-meta .tx-when {{ flex-shrink:0; }}
.tx-amt {{ font-size: 17px; font-weight: 600; color: var(--ink); font-variant-numeric: tabular-nums; letter-spacing: -.022em; }}

/* meters */
.meter-row {{ display:grid; grid-template-columns: 36px 1fr auto; gap: 16px; align-items:center; padding: 12px 0; }}
/* A category line (cat_line): the same columns on every line of a list, so the bars end together
   and amounts sit level with names, notes level with bars, whether a line has a note or not. */
.cat-line {{ grid-template-columns: 36px minmax(0, 1fr) var(--amt-w, 96px); grid-template-rows: 20px 16px; row-gap: 6px;
  column-gap: 16px; grid-template-areas: "icon name amt" "icon bar note"; }}
.cat-line.noted {{ --amt-w: 184px; }}
.cat-line.noted-short {{ --amt-w: 136px; }}
.cat-line.chev {{ grid-template-columns: 36px minmax(0, 1fr) var(--amt-w, 96px) 16px;
  grid-template-areas: "icon name amt chev" "icon bar note chev"; }}
.cat-line > .cat-icon {{ grid-area: icon; }}
.cat-line > .meter-name {{ grid-area: name; margin: 0; line-height: 20px; min-width: 0; padding-right: 52px;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; display: block; }}
.cat-line > .meter-share {{ grid-area: name; justify-self: end; line-height: 20px; font-size: 15px; font-weight: 500;
  color: var(--ink2); font-variant-numeric: tabular-nums; }}
.cat-line > .meter-amt {{ grid-area: amt; line-height: 20px; min-width: 0; white-space: nowrap; }}
.cat-line > .meter {{ grid-area: bar; }}
.cat-line > .meter-note {{ grid-area: note; margin: 0; line-height: 16px; text-align: right; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.cat-line > .row-chev {{ grid-area: chev; }}
.cat-line {{ transition: opacity .35s var(--ease); }}
.cat-line.dim {{ opacity: .45; }}
.meter-name {{ font-size: 15px; font-weight: 600; color: var(--ink); display:flex; justify-content:space-between; margin-bottom: 8px; letter-spacing: -.01em; }}
.meter-name span {{ color: var(--ink2); font-weight: 500; }}
.meter {{ height: 6px; background: color-mix(in srgb, var(--ink) 8%, transparent); border-radius: 999px; overflow: hidden; }}
.meter i {{ display:block; height:100%; border-radius: 999px; min-width: 6px; background: var(--c); }}
.meter-amt {{ font-size: 15px; font-weight: 600; color: var(--ink); font-variant-numeric: tabular-nums; min-width: 78px; text-align:right; }}

.ring-wrap {{ display:flex; align-items:center; justify-content: flex-start; gap: 40px; flex-wrap: wrap; }}

.kv-label {{ font-size: 14px; color: var(--ink2); }}
.kv-value {{ font-family: var(--display); font-size: 28px; font-weight: 600; color: var(--ink); margin-bottom: 12px; font-variant-numeric: tabular-nums; }}

.empty {{ text-align: left; padding: 24px; background: var(--card); border-radius: 20px; }}
.empty h3 {{ font-family: var(--display) !important; font-size: 20px; font-weight: 600; margin: 0 0 4px; padding: 0 !important; color: var(--ink); }}
.empty p {{ margin: 0 !important; }}

/* ---------- global nav: thin translucent bar ---------- */
.st-key-gnav {{
  position: fixed !important; top: 0; left: 0; right: 0; z-index: 999990; height: 48px;
  background: var(--nav); -webkit-backdrop-filter: saturate(180%) blur(20px); backdrop-filter: saturate(180%) blur(20px);
  border-bottom: 1px solid color-mix(in srgb, var(--hair) 60%, transparent);
  padding: 0 max(var(--gutter), calc((100% - var(--wrap)) / 2)) !important; align-items: center !important; flex-wrap: nowrap !important;
}}
.st-key-gnav {{ justify-content: flex-start !important; gap: 28px !important; }}
.st-key-gnav > div {{ flex: 0 0 auto; display: flex; }}
[data-testid="stHeaderActionElements"], .hero-title a, .sec-title a {{ display: none !important; }}
.st-key-gnav > div:nth-child(2) {{ flex: 1 1 auto; justify-content: flex-start; }}
.st-key-gnav > div:last-child {{ justify-content: flex-end !important; }}
.st-key-gnav_actions {{ justify-content: flex-end !important; }}
/* tablets and up, apple.com's bar: the wordmark at the left edge, the pages in the middle, the actions
   at the right edge. The two sides take equal shares of the width, so the pages sit in the centre. */
@media (min-width: 768px) {{
  .st-key-gnav {{ justify-content: space-between !important; gap: 24px !important; }}
  .st-key-gnav > div {{ flex: 1 1 0; min-width: max-content; }}
  .st-key-gnav > div:nth-child(2) {{ flex: 0 0 auto; justify-content: center; }}
}}
.st-key-gnav [data-testid="stElementContainer"], .st-key-gnav [data-testid="stMarkdownContainer"] {{ margin: 0 !important; }}
.st-key-gnav [data-testid="stMarkdownContainer"] > div {{ margin: 0 !important; }}
.st-key-cta_row {{ margin: 0; flex-wrap: nowrap !important; }}
.st-key-page_head {{ align-items: flex-end !important; gap: 24px !important; flex-wrap: nowrap !important; }}
.st-key-page_head > div:first-child {{ flex: 1 1 auto; min-width: 0; }}
.st-key-section_row {{ align-items: flex-end !important; gap: 16px !important; flex-wrap: wrap !important; justify-content: space-between; }}
.st-key-section_row > div:first-child {{ flex: 1 1 auto; min-width: 0; }}
.brand {{ line-height: 48px; font-family: var(--display); font-size: 19px; font-weight: 600; letter-spacing: -.02em; color: var(--ink); white-space: nowrap; display:flex; align-items:center; gap: 8px; }}
.brand-mark {{ display: block; flex-shrink: 0; }}
.st-key-gnav_links {{ gap: 4px !important; flex-wrap: nowrap !important; }}
.st-key-gnav_links [data-testid="stPageLink"] a {{ padding: 4px 12px !important; margin: 0 !important; border-radius: 999px !important; background: transparent !important; }}
.st-key-gnav_links [data-testid="stPageLink"] a :is(p, span) {{ color: var(--ink) !important; opacity: .8; font-size: 13px !important; font-weight: 400 !important; white-space: nowrap; transition: opacity .2s; }}
.st-key-gnav_links [data-testid="stPageLink"] a:hover :is(p, span) {{ opacity: 1; }}
.st-key-gnav_links [data-testid="stPageLink"] a [data-testid="stIconMaterial"] {{ display: none; }}
[class*="st-key-nl_on_"] [data-testid="stPageLink"] a :is(p, span) {{ opacity: 1 !important; font-weight: 600 !important; }}
.st-key-gnav_actions {{ gap: 8px !important; flex-wrap: nowrap !important; align-items: center; }}
.st-key-gnav .st-key-nav_add button {{ min-height: 28px !important; height: 28px; padding: 0 12px !important; border-radius: 980px !important; }}

.st-key-gnav .st-key-nav_add button p {{ font-size: 13px !important; }}
/* .st-key-gnav in front: the pill rule for every button comes later and would otherwise ring it in blue */
.st-key-gnav .st-key-nav_theme .stButton > button {{ min-height: 30px !important; width: 30px; height: 30px; padding: 0 !important; border-radius: 50% !important;
  background: transparent !important; border: none !important; }}
.st-key-gnav .st-key-nav_theme .stButton > button:hover {{ background: color-mix(in srgb, var(--ink) 8%, transparent) !important; }}
.st-key-gnav .st-key-nav_theme .stButton > button span {{ color: var(--ink) !important; font-size: 18px !important; }}
/* narrow tablets: Add shrinks to its + (its name stays "Add expense"), so the pages keep the bar's centre */
@media (min-width: 768px) and (max-width: 899px) {{
  .st-key-gnav .st-key-nav_add button {{ width: 30px; height: 30px; min-height: 30px !important; padding: 0 !important; border-radius: 50% !important; }}
  .st-key-gnav .st-key-nav_add button p {{ font-size: 0 !important; }}
  .st-key-gnav .st-key-nav_add button p::after {{ content: "+"; font-size: 20px; line-height: 1; }}
}}

/* account menu: the initial in a circle */
.st-key-acct [data-testid="stPopoverButton"] {{
  width: 28px; height: 28px; min-height: 28px !important; padding: 0 !important; border-radius: 50% !important; justify-content: center;
  background: color-mix(in srgb, var(--ink) 12%, transparent) !important; border: none !important; box-shadow: none !important;
  transition: background .2s var(--ease) !important;
}}
.st-key-acct [data-testid="stPopoverButton"]:hover, .st-key-acct [aria-expanded="true"] [data-testid="stPopoverButton"] {{ background: color-mix(in srgb, var(--ink) 20%, transparent) !important; }}
.st-key-acct [data-testid="stPopoverButton"] p {{ color: var(--ink) !important; font-size: 13px !important; font-weight: 600 !important; margin: 0 !important; }}
.st-key-acct [data-testid="stPopoverButton"] [data-testid="stIconMaterial"] {{ display: none; }}
.st-key-acct [data-testid="stPopoverButton"] > div > div:last-child:not(:first-child) {{ display: none; }}
[data-testid="stPopoverBody"] {{ background: var(--tile) !important; border: 1px solid var(--hair) !important; border-radius: 18px !important;
  box-shadow: var(--shadow-menu) !important; padding: 16px 8px 8px !important; min-width: 260px; }}
[data-testid="stPopoverBody"] div:not(.acct-who) {{ border: none !important; box-shadow: none !important; }}
[data-testid="stPopoverBody"] > div {{ background: transparent !important; border-radius: 0 !important; }}
[data-testid="stPopoverBody"] :is(.stButton, .stDownloadButton) > button > div {{ justify-content: flex-start !important; }}
[data-testid="stPopoverBody"] [data-testid="stElementContainer"] {{ width: 100% !important; }}
[data-testid="stPopoverBody"] [data-testid="stVerticalBlock"] {{ gap: 2px !important; }}
.acct-who {{ display: flex; gap: 12px; align-items: center; padding: 0 8px 12px; margin-bottom: 8px; border-bottom: 1px solid var(--hair); }}
.acct-who b {{ display: block; font-size: 15px; color: var(--ink); font-weight: 600; }}
.acct-who span:not(.acct-avatar) {{ display: block; font-size: 13px; color: var(--ink2); word-break: break-all; }}
.acct-avatar {{ width: 40px; height: 40px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0;
  background: var(--accent); color: var(--on-accent) !important; font-weight: 600; font-size: 17px; }}
/* every row of the account menu alike: its buttons, the download and the Privacy link */
[data-testid="stPopoverBody"] :is(.stButton, .stDownloadButton) > button, [data-testid="stPopoverBody"] [data-testid="stPageLink"] a {{
  width: 100%; justify-content: flex-start; padding: 8px 12px !important; margin: 0 !important; border-radius: 10px !important; border: none !important;
  background: transparent !important; min-height: 0 !important; }}
[data-testid="stPopoverBody"] :is(.stButton, .stDownloadButton) > button :is(p, span), [data-testid="stPopoverBody"] [data-testid="stPageLink"] a :is(p, span) {{ color: var(--ink) !important; font-size: 15px !important; font-weight: 400 !important; text-decoration: none !important; }}
[data-testid="stPopoverBody"] :is(.stButton, .stDownloadButton) > button:hover, [data-testid="stPopoverBody"] [data-testid="stPageLink"] a:hover {{ background: var(--alt) !important; }}
[data-testid="stPopoverBody"] .st-key-acct_delete button :is(p, span) {{ color: var(--negative) !important; }}

/* sign-in page */
/* Signed-out pages keep Streamlit's own top padding (6rem), the one the page first paints with, so
   nothing jumps when these styles arrive; the card's margin makes up the rest. */
.block-container:has(.st-key-auth_card), .block-container:has(.st-key-privacy_public) {{ padding-top: 6rem !important; }}
.st-key-auth_card {{ max-width: 380px; margin: max(0px, calc(9vh - 3rem)) auto 64px; width: 100%; gap: 12px !important; }}
.auth-head {{ text-align: center; margin-bottom: 16px; }}
.auth-brand {{ justify-content: center; margin-bottom: 20px; line-height: 1; }}
/* Fields and buttons on these pages share one shape and one height: 12px corners, 44px tall. A field's
   edge is --edge, at least 3:1 against the page and the field in both themes, so you can see where to type.
   Typed text is 17px: under 16px, iPhones zoom the page in when a field is tapped. */
.st-key-auth_card [data-baseweb="input"] {{ background: var(--alt) !important; border-color: var(--edge) !important; height: 44px !important; }}
.st-key-auth_card [data-baseweb="input"]:focus-within {{ background: var(--bg) !important; border-color: var(--accent) !important; }}
.st-key-auth_card input {{ font-size: 17px !important; }}
.st-key-auth_card :is(.stButton, .stFormSubmitButton) > button:not([data-testid*="tertiary"]) {{
  border-radius: 12px !important; min-height: 44px !important; padding: 0 16px !important; }}
.st-key-auth_card :is(.stButton, .stFormSubmitButton) > button[kind^="primary"] p {{ font-weight: 600 !important; }}
.st-key-auth_card .st-key-FormSubmitter-sign_in-Sign-in {{ margin-top: 4px; }}
.st-key-auth_card .stCheckbox label p {{ font-size: 15px !important; }}
/* "Forgot password?" sits at the right end of the Password label's line. In the code it follows the
   field, so Tab reaches it after the password, not in between the two fields. */
.st-key-si_pw {{ position: relative; }}
.st-key-si_pw .st-key-to_forgot {{ position: absolute; top: 0; right: 0; width: auto !important; z-index: 1; }}
/* An unticked box reads as off: Streamlit's is solid white, which on the dark theme looks ticked. */
.stCheckbox label:has(input:not(:checked)) > span:first-child {{ background: var(--alt) !important; border: 1px solid var(--edge) !important; }}
/* Reached with Tab, a checkbox shows the same ring as buttons (Streamlit's own is a faint wash). */
.stCheckbox label:has(input:focus-visible) > span:first-child {{ outline: 2px solid var(--accent) !important; outline-offset: 2px; }}
.st-key-auth_card .st-key-to_forgot .stFormSubmitButton > button {{ padding: 0 !important; min-height: 0 !important;
  border: none !important; background: transparent !important; box-shadow: none !important; }}
.st-key-auth_card .st-key-to_forgot .stFormSubmitButton > button:hover :is(p, span) {{ text-decoration: underline; }}
.st-key-auth_card .st-key-to_forgot .stFormSubmitButton > button :is(p, span) {{ color: var(--link) !important; font-size: 14px !important;
  font-weight: 400 !important; letter-spacing: 0; }}
/* While the server works on a press (the page script sets data-busy), the button says so and can't be
   pressed again. */
.st-key-auth_card button[data-busy] {{ pointer-events: none; cursor: progress; position: relative; opacity: .85; }}
.st-key-auth_card button[data-busy] > * {{ visibility: hidden; }}
.st-key-auth_card button[data-busy]::after {{ content: attr(data-busy); position: absolute; inset: 0; display: grid; place-items: center;
  font-size: 17px; font-weight: 600; }}
.auth-head h1 {{ font-family: var(--display) !important; font-size: 40px; line-height: 1.1; font-weight: 600; letter-spacing: -.01em;
  color: var(--ink); margin: 0; padding: 0 !important; }}
.auth-head p {{ font-size: 17px; color: var(--ink2) !important; margin: 12px 0 0 !important; }}
.auth-error {{ text-align: center; font-size: 15px; color: var(--negative) !important; margin: 0 0 8px !important;
  background: color-mix(in srgb, var(--negative) 8%, transparent); border-radius: 12px; padding: 12px 16px; }}
.auth-or {{ display: flex; align-items: center; gap: 12px; color: var(--ink3); font-size: 13px; margin: 8px 0; }}
.auth-or::before, .auth-or::after {{ content: ""; flex: 1; height: 1px; background: var(--hair); }}
.st-key-auth_switch {{ margin-top: 12px; }}
.auth-switch-text {{ font-size: 15px; color: var(--ink2); }}
.st-key-auth_switch .stButton > button :is(p, span) {{ color: var(--link) !important; font-size: 15px !important; }}
/* forgotten password */
.auth-mark {{ width: 64px; height: 64px; border-radius: 50%; margin: 0 auto 20px; display: grid; place-items: center;
  color: var(--link); background: color-mix(in srgb, var(--accent) 11%, transparent); }}
.auth-mark.quiet {{ color: var(--ink2); background: var(--alt); }}
.auth-head p b {{ color: var(--ink); font-weight: 600; overflow-wrap: anywhere; }}
.st-key-auth_help {{ background: var(--alt); border-radius: 18px; padding: 20px !important; gap: 16px !important;
  margin-top: 4px; animation: helpIn .5s var(--ease) both; }}
@keyframes helpIn {{ from {{ opacity: 0; transform: translateY(8px); }} }}
.auth-help {{ display: flex; gap: 12px; align-items: flex-start; padding-bottom: 8px; }}
.auth-help-icon {{ flex-shrink: 0; width: 40px; height: 40px; border-radius: 50%; display: grid; place-items: center;
  color: var(--link); background: color-mix(in srgb, var(--accent) 16%, transparent); }}
.auth-help b {{ display: block; font-size: 15px; font-weight: 600; color: var(--ink); line-height: 1.3; }}
.auth-help div > span {{ display: block; font-size: 14px; color: var(--ink2); line-height: 1.45; margin-top: 2px; }}
.st-key-auth_help .stButton > button {{ background: var(--accent) !important; color: var(--on-accent) !important; border-color: var(--accent) !important; }}
.st-key-auth_help .stButton > button :is(p, span) {{ color: var(--on-accent) !important; }}
.auth-fine {{ font-size: 14px; color: var(--ink2) !important; line-height: 1.5; text-align: center; margin: 0 0 4px !important; }}
.auth-fine.center {{ margin-top: 12px !important; }}
.auth-note {{ font-size: 13px; color: var(--ink2) !important; background: var(--alt); border-radius: 12px; padding: 12px 16px;
  line-height: 1.5; text-align: center; margin: 0 0 12px !important; }}
.auth-note b {{ color: var(--ink); font-weight: 600; }}
@media (prefers-reduced-motion: reduce) {{ .st-key-auth_help {{ animation: none; }} }}
.st-key-cookiehost, .st-key-themecookie {{ position: absolute !important; width: 0 !important; height: 0 !important; overflow: hidden; }}

.range-note {{ text-align: left; font-size: 13px; color: var(--ink2) !important; margin: 8px 0 4px !important; }}
/* import review */
.imp-line {{ font-size: 15px; color: var(--ink) !important; margin: 0 0 8px !important; line-height: 1.45; }}
.imp-warn {{ margin-top: 16px !important; font-weight: 600; }}
.imp-table {{ width: 100%; border-collapse: collapse; margin: 12px 0 4px; font-size: 14px; }}
.imp-table td {{ padding: 8px 8px; border-bottom: 1px solid var(--hair); color: var(--ink); }}
.imp-table td.num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
.imp-more {{ font-size: 13px; color: var(--ink2) !important; margin: 4px 0 0 !important; }}
.imp-skip {{ margin: 0 0 12px; padding-left: 20px; font-size: 14px; color: var(--ink2); }}
.imp-skip li {{ margin: 2px 0; }}
/* moving older expenses into the newer categories: a heading per category, its expenses ticked below */
.recat-head {{ display: flex; align-items: center; gap: 10px; margin: 16px 0 4px; font-size: 15px; color: var(--ink); }}
.recat-head span:last-child {{ font-size: 13px; color: var(--ink2); }}
.field-hint {{ font-size: 12px; color: var(--ink2) !important; margin: 4px 2px 0 !important; }}
/* the category guess note: one quiet line under Category and Paid with, its room always kept */
[data-testid="stMarkdownContainer"] p.add-hint {{ font-size: 13px !important; line-height: 18px; min-height: 18px; margin: -8px 2px 0 !important; color: var(--ink2) !important; }}
/* sign-up: the rule under the password field, and an error under the field it's about */
[data-testid="stMarkdownContainer"] p.auth-field-note {{ font-size: 13px !important; line-height: 1.4; color: var(--ink2) !important; margin: -8px 2px 4px !important; }}
[data-testid="stMarkdownContainer"] p.auth-field-note.bad {{ color: var(--negative) !important; }}
[data-testid="stMarkdownContainer"] p.field-error {{ font-size: 13px !important; line-height: 1.4; color: var(--negative) !important; margin: -8px 2px 0 !important; }}
/* an unused st.empty() slot (a field with nothing wrong) takes no room in the form's spacing */
[data-testid="stElementContainer"]:has(> [data-testid="stEmpty"]) {{ display: none; }}
/* Example text in empty fields is grey, so a field never looks already filled in. */
[data-testid="stTextInput"] input::placeholder, [data-testid="stNumberInput"] input::placeholder, textarea::placeholder {{
  color: var(--ink3) !important; opacity: 1 !important; -webkit-text-fill-color: var(--ink3) !important; }}
/* Words that depend on the device: "Click" with a mouse, "Tap" on a touch screen. */
.v-tch {{ display: none; }}
@media (hover: none) and (pointer: coarse) {{ .v-ptr {{ display: none; }} .v-tch {{ display: inline; }} }}

/* one-time offers: bring in the old expenses.csv; move older expenses into the newer categories */
:is(.st-key-csv_offer, .st-key-cat_offer) {{ margin: 0; width: 100%; background: var(--alt); border-radius: 14px; padding: 8px 8px 8px 20px !important;
  flex-wrap: nowrap !important; }}
:is(.st-key-csv_offer, .st-key-cat_offer) > div:first-child {{ flex: 1 1 auto; }}
:is(.st-key-csv_offer, .st-key-cat_offer) .undo-text {{ color: var(--ink) !important; line-height: 1.4; padding: 8px 0; }}
:is(.st-key-csv_offer, .st-key-cat_offer) :is([data-testid="stElementContainer"], [data-testid="stMarkdownContainer"]) {{ margin: 0 !important; }}
:is(.st-key-csv_import, .st-key-cat_review) button :is(p, span) {{ color: var(--link) !important; font-weight: 600 !important; }}
:is(.st-key-csv_dismiss, .st-key-cat_dismiss) button span {{ color: var(--ink2) !important; font-size: 18px !important; }}

/* ---------- buttons: Apple pills ---------- */
.stButton > button, .stFormSubmitButton > button, .st-key-cta_row [data-testid="stPageLink"] a {{
  border-radius: 980px !important; font-weight: 400 !important; padding: 12px 24px !important; min-height: 0 !important;
  background: transparent !important; color: var(--link) !important; border: 1px solid var(--link) !important; box-shadow: none !important;
  transition: background .2s var(--ease), color .2s var(--ease) !important;
}}
.stButton > button:hover, .st-key-cta_row [data-testid="stPageLink"] a:hover {{ background: var(--link) !important; color: var(--on-accent) !important; }}
.stButton > button:hover :is(p, span), .st-key-cta_row [data-testid="stPageLink"] a:hover :is(p, span) {{ color: var(--on-accent) !important; }}
.st-key-cta_row [data-testid="stPageLink"] a :is(p, span) {{ color: var(--link) !important; font-size: 17px !important; }}
.st-key-cta_row [data-testid="stPageLink"] a [data-testid="stIconMaterial"] {{ display: none; }}
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind^="primary"], button[data-testid="stBaseButton-primary"], button[data-testid="stBaseButton-primaryFormSubmit"] {{
  background: var(--accent) !important; border-color: var(--accent) !important; color: var(--on-accent) !important;
}}
.stButton > button[kind="primary"]:hover, .stFormSubmitButton > button[kind^="primary"]:hover, button[data-testid="stBaseButton-primary"]:hover {{ background: var(--accent-hover) !important; }}
button[data-testid="stBaseButton-primary"] :is(p, span) {{ color: var(--on-accent) !important; }}
.stButton > button[kind="primary"] :is(p, span), .stFormSubmitButton > button[kind^="primary"] :is(p, span) {{ color: var(--on-accent) !important; }}
.stButton > button[kind="tertiary"] {{ border: none !important; padding: 4px 8px !important; }}
.stButton > button[kind="tertiary"]:hover {{ background: transparent !important; }}
.stButton > button[kind="tertiary"]:hover :is(p, span) {{ color: var(--link) !important; text-decoration: underline; }}
.stButton > button p, .stFormSubmitButton > button p {{ color: inherit !important; font-size: 17px !important; font-weight: 400 !important; letter-spacing: -.022em; }}
/* Light text on the accent reads thin at 400; 500 holds up against that much blue. */
.stButton > button[kind="primary"] p, .stFormSubmitButton > button[kind^="primary"] p {{ font-weight: 500 !important; }}
.st-key-cta_row .stButton > button, .st-key-cta_row [data-testid="stPageLink"] a {{ justify-content: center; white-space: nowrap; padding: 8px 20px !important; }}
.st-key-cta_row .stButton > button p, .st-key-cta_row [data-testid="stPageLink"] a :is(p, span) {{ font-size: 15px !important; }}
.stApp button:focus-visible, .stApp a:focus-visible {{ outline: 2px solid var(--accent) !important; outline-offset: 3px; }}
[data-testid="stForm"] {{ border: none !important; padding: 0 !important; }}

/* ---------- native widgets ---------- */
.stApp label, [data-testid="stWidgetLabel"] p {{ color: var(--ink2) !important; font-size: 14px !important; font-weight: 400 !important; }}
/* the field's edge in --edge, not the hairline: a box you type into needs 3:1 against the page to be seen (WCAG 1.4.11) */
[data-baseweb="input"], [data-baseweb="select"] > div, [data-baseweb="textarea"], .stDateInput > div > div {{
  background: var(--bg) !important; border: 1px solid var(--edge) !important; border-radius: 12px !important; transition: border-color .2s, box-shadow .2s;
}}
[data-baseweb="input"]:focus-within, [data-baseweb="select"] > div:focus-within {{ border-color: var(--accent) !important; box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 25%, transparent) !important; }}
[data-baseweb="input"] > div, .stNumberInput button {{ background: transparent !important; }}
/* The show-password eye: the labels' grey (Streamlit's own is near-black, lost on the dark theme),
   and 12px from the right edge, the same as the text's inset on the left. */
[data-testid="stTextInputRootElement"]:has(button) {{ padding-right: 4px !important; }}
[data-baseweb="input"] button {{ color: var(--ink2) !important; }}
[data-baseweb="input"] button svg {{ fill: currentColor !important; }}
[data-baseweb="input"] button:hover {{ color: var(--ink) !important; }}
.stNumberInput button {{ display: none !important; }}   /* − and + mean nothing for money (5.3) */
.stNumberInput input::-webkit-outer-spin-button, .stNumberInput input::-webkit-inner-spin-button {{ -webkit-appearance: none; margin: 0; }}
.stNumberInput input {{ -moz-appearance: textfield; }}
[data-testid="InputInstructions"] {{ display: none !important; }}
/* Icon buttons carry a real label for screen readers (8.1); only the icon shows. */
:is(.st-key-undo_dismiss, .st-key-nav_theme, .st-key-csv_dismiss, .st-key-cat_dismiss, [class*="st-key-txedit_"], [class*="st-key-txdel_"]) button [data-testid="stMarkdownContainer"] {{
  position: absolute !important; width: 1px !important; height: 1px !important; overflow: hidden !important;
  clip: rect(0 0 0 0) !important; clip-path: inset(50%) !important; white-space: nowrap !important; margin: 0 !important; }}   /* "Press Enter to submit form" (5.4) */
[data-testid="stDialog"] .add-flash {{ font-size: 14px; font-weight: 500; color: var(--positive) !important; margin: -4px 0 8px; }}
[data-baseweb="input"] input, [data-baseweb="select"] div, [data-baseweb="textarea"] textarea {{ color: var(--ink) !important; background: transparent !important; -webkit-text-fill-color: var(--ink) !important; font-size: 17px; }}
[data-baseweb="select"] svg {{ color: var(--ink2) !important; }}
[data-baseweb="popover"] > div, [data-baseweb="menu"], ul[role="listbox"], [data-baseweb="calendar"], [data-baseweb="datepicker"] {{
  background: var(--tile) !important; border-radius: 14px !important; border: 1px solid var(--hair) !important; box-shadow: var(--shadow-menu) !important;
}}
ul[role="listbox"] li, [data-baseweb="menu"] li {{ color: var(--ink) !important; background: transparent !important; }}
ul[role="listbox"] li:hover, [data-baseweb="menu"] li:hover, ul[role="listbox"] li[aria-selected="true"] {{ background: var(--alt) !important; }}
/* The date picker is Streamlit's and keeps its light theme whatever Ledger's is. Under Ledger's text
   colour that gave light-on-light in dark mode: the month and weekday bars, the empty cells before the
   1st and the hover circle. So its own fills go and Ledger's colours take over. Days are told apart by
   their labels ("Selected. …", "… It's available.", "Not available. …"): the picker sets no other state. */
[data-baseweb="calendar"] div, [data-baseweb="calendar"] [role="gridcell"]::after {{ background-color: transparent !important; }}
[data-baseweb="calendar"] * {{ color: var(--ink); }}
[data-baseweb="calendar"] [role="gridcell"][aria-label*="It's available"]:hover::after {{ background-color: var(--alt) !important; }}
[data-baseweb="calendar"] [role="gridcell"][aria-label^="Not available"], [data-baseweb="calendar"] [role="gridcell"][aria-label^="Not available"] * {{ color: var(--ink3) !important; }}
[data-baseweb="calendar"] [role="gridcell"][aria-label^="Selected"]::after {{ background-color: var(--accent) !important; border-color: var(--accent) !important; }}
[data-baseweb="calendar"] [role="gridcell"][aria-label^="Selected"], [data-baseweb="calendar"] [role="gridcell"][aria-label^="Selected"] * {{ color: var(--on-accent) !important; }}

/* segmented control & pills: apart, on one 8px step, never touching */
[data-testid="stButtonGroup"] {{ justify-content: flex-start; }}
[data-testid="stButtonGroup"] > div {{ gap: 8px !important; }}
[data-testid="stButtonGroup"] button {{
  border-radius: 999px !important; background: transparent !important; border: 1px solid var(--hair) !important; color: var(--ink) !important; box-shadow: none !important;
}}
[data-testid="stButtonGroup"] button[kind$="Active"], [data-testid="stButtonGroup"] button[aria-checked="true"], [data-testid="stButtonGroup"] button[aria-pressed="true"] {{
  background: color-mix(in srgb, var(--ink) 7%, transparent) !important; color: var(--ink) !important; border-color: var(--ink) !important;
}}
[data-testid="stButtonGroup"] button p {{ color: inherit !important; font-size: 14px !important; }}

/* activity period switch: one grey track, the chosen period sits on a raised white pill */
.st-key-filters [data-testid="stWidgetLabel"] {{ justify-content: flex-start; display: flex; }}
.st-key-tx_range [data-testid="stButtonGroup"] > div {{ background: var(--alt); border-radius: 999px; padding: 4px; gap: 2px !important; display: inline-flex; flex-wrap: nowrap; }}
.st-key-tx_range [data-testid="stButtonGroup"] button {{ border: none !important; background: transparent !important; padding: 8px 20px !important; min-height: 0 !important; color: var(--ink2) !important; }}
.st-key-tx_range [data-testid="stButtonGroup"] button[kind$="Active"], .st-key-tx_range [data-testid="stButtonGroup"] button[aria-checked="true"] {{
  background: var(--bg) !important; color: var(--ink) !important; box-shadow: var(--shadow-lift) !important;
}}
.st-key-tx_range [data-testid="stButtonGroup"] > div {{ background: var(--card); }}
.st-key-tx_range [data-testid="stButtonGroup"] button p {{ font-size: 14px !important; font-weight: 500; }}
.tx-summary {{ text-align: left; font-size: 15px; color: var(--ink2); margin: 0 0 4px; }}
.tx-summary b {{ color: var(--ink); font-weight: 600; font-variant-numeric: tabular-nums; }}
/* search and filters over the list: the field takes the row, Filters sits at its end */
.st-key-tx_tools {{ margin: 0 0 12px; flex-wrap: nowrap !important; }}
.st-key-tx_tools > div:first-child {{ flex: 1 1 auto; min-width: 0; }}
.st-key-tx_tools [data-baseweb="input"] {{ height: 40px; border-radius: 12px !important; }}
.st-key-tx_tools [data-testid="stPopoverButton"] {{
  height: 40px; min-height: 40px !important; padding: 0 16px !important; border-radius: 980px !important;
  background: transparent !important; border: 1px solid var(--hair) !important; box-shadow: none !important; color: var(--ink) !important;
}}
.st-key-tx_tools [data-testid="stPopoverButton"] :is(p, span) {{ color: var(--ink) !important; font-size: 15px !important; }}
.st-key-tx_tools [data-testid="stPopoverButton"]:hover {{ background: color-mix(in srgb, var(--ink) 5%, transparent) !important; }}
.st-key-tx_filters_on [data-testid="stPopoverButton"] {{ border-color: var(--link) !important; background: color-mix(in srgb, var(--link) 8%, transparent) !important; }}
.st-key-tx_filters_on [data-testid="stPopoverButton"] :is(p, span) {{ color: var(--link) !important; font-weight: 600 !important; }}
.field-hint.bad {{ color: var(--negative) !important; }}
.st-key-tx_more_row {{ margin-top: 12px; }}
.tx-more-note {{ margin: 0 !important; font-size: 13px; color: var(--ink2); }}
.err-card {{ margin: 24px 0 16px; }}
/* the privacy page: a readable column of text */
.st-key-privacy_doc {{ max-width: 680px; }}
.st-key-privacy_doc h1 {{ font-family: var(--display); font-size: 34px !important; font-weight: 600 !important; margin: 0 0 8px !important; padding: 0 !important; }}
.st-key-privacy_doc h2 {{ font-family: var(--display); font-size: 22px !important; font-weight: 600 !important; margin: 32px 0 8px !important; padding: 0 !important; color: var(--ink); }}
.st-key-privacy_doc :is(p, li) {{ font-size: 17px !important; line-height: 1.55 !important; color: var(--ink); }}
.st-key-privacy_doc li {{ margin-bottom: 8px; }}
.st-key-privacy_doc code {{ font-size: 15px; background: var(--alt); color: var(--ink); padding: 1px 6px; border-radius: 6px; }}
.st-key-privacy_public {{ max-width: 680px; margin: 0 auto; padding: 0 0 48px; }}
.privacy-back a, .auth-legal a {{ color: var(--link) !important; text-decoration: none; }}
.privacy-back a:hover, .auth-legal a:hover {{ text-decoration: underline; }}
.auth-legal {{ text-align: center; font-size: 14px; margin: 16px 0 0 !important; }}
.st-key-err_actions [data-testid="stPageLink"] a {{ border: 1px solid var(--link); border-radius: 980px; padding: 8px 20px !important; }}
.st-key-err_actions [data-testid="stPageLink"] a :is(p, span) {{ color: var(--link) !important; }}

/* dialog */
[data-testid="stDialog"] [role="dialog"] {{ background: var(--tile) !important; border-radius: 28px !important; border: none !important;
  box-shadow: var(--shadow-float) !important; }}
[data-testid="stDialog"] [role="dialog"] h2, [data-testid="stDialog"] [role="dialog"] div {{ color: var(--ink); }}
[data-testid="stDialog"] [role="dialog"] h2 {{ font-family: var(--display) !important; font-weight: 600 !important; font-size: 28px !important; }}
[data-testid="stDialog"] button[aria-label="Close"] svg {{ color: var(--ink2); }}

[data-testid="stExpander"] details {{ background: transparent !important; border: none !important; border-top: 1px solid var(--hair) !important; border-bottom: 1px solid var(--hair) !important; border-radius: 0 !important; max-width: none; margin: 0; }}
[data-testid="stExpander"] summary p {{ color: var(--ink) !important; font-weight: 600; font-size: 17px !important; }}
[data-testid="stExpander"] summary:hover {{ background: transparent !important; }}
[data-testid="stToast"] {{ background: var(--tile) !important; color: var(--ink) !important; border-radius: 16px !important; box-shadow: var(--shadow-menu) !important; }}
[data-testid="stCaptionContainer"] p {{ color: var(--ink2) !important; }}
.js-plotly-plot .plotly .main-svg {{ background: transparent !important; }}
/* charts: an ordinary pointer instead of Plotly's crosshair, and tooltips as rounded cards */
.js-plotly-plot .plotly .nsewdrag, .js-plotly-plot .plotly [class*="cursor-"], .js-plotly-plot .plotly .draglayer * {{ cursor: default !important; }}
.js-plotly-plot .hoverlayer .hovertext {{ filter: var(--shadow-tip); animation: tipIn .18s var(--ease) both; }}
.js-plotly-plot .hoverlayer .hovertext path {{ stroke-width: 14px !important; stroke-linejoin: round !important; }}
.js-plotly-plot .hoverlayer .hovertext text {{ letter-spacing: -.01em; }}
@keyframes tipIn {{ from {{ opacity: 0; }} }}
/* Plotly outlines the hover guide line in a contrasting colour; keep only the hairline itself */
.js-plotly-plot .hoverlayer .spikeline {{ stroke-width: 1px !important; }}

@media (max-width: 860px) {{
  .s3 {{ grid-column: span 6; }} .s4, .s6, .s8 {{ grid-column: span 12; }}
  .bento.stats > .tile {{ grid-column: span 6; }}
  .bento.stats > .tile:last-child:nth-child(odd) {{ grid-column: span 12; }}
  .st-key-gnav_links [data-testid="stPageLink"] a {{ padding: 4px 8px !important; }}
}}
/* ---- phones: a slim bar on top (wordmark, add, appearance, account) and the pages as tabs at the bottom,
   where a thumb reaches them. A blurred element traps anything fixed inside it, so the blur moves to a
   layer behind the bar and the tab bar carries its own. */
@media (max-width: 767px) {{
  .st-key-gnav {{ height: 52px; padding: 0 8px 0 16px !important; gap: 8px !important; background: transparent;
    -webkit-backdrop-filter: none; backdrop-filter: none; }}
  .st-key-gnav::before {{ content: ""; position: absolute; inset: 0; z-index: -1; background: var(--nav);
    -webkit-backdrop-filter: saturate(180%) blur(20px); backdrop-filter: saturate(180%) blur(20px); }}
  .st-key-gnav > div:nth-child(2) {{ flex: 1 1 auto; overflow: visible; }}
  .st-key-gnav_links {{
    position: fixed !important; left: 0; right: 0; bottom: 0; z-index: 999990; margin: 0 !important; width: auto !important;
    height: calc(56px + env(safe-area-inset-bottom)); padding: 0 8px env(safe-area-inset-bottom) !important;
    justify-content: space-around !important; align-items: stretch !important; gap: 0 !important;
    background: var(--nav); -webkit-backdrop-filter: saturate(180%) blur(20px); backdrop-filter: saturate(180%) blur(20px);
    border-top: 1px solid color-mix(in srgb, var(--hair) 60%, transparent);
  }}
  .st-key-gnav_links > div {{ flex: 1 1 0 !important; min-width: 0 !important; width: auto !important; }}
  .st-key-gnav_links > div > div, .st-key-gnav_links [data-testid="stElementContainer"],
  .st-key-gnav_links [data-testid="stPageLink"], .st-key-gnav_links [data-testid="stPageLink"] > div {{ width: 100% !important; height: 100%; }}
  .st-key-gnav_links [data-testid="stPageLink"] a {{
    flex-direction: column !important; justify-content: center !important; align-items: center !important; gap: 2px !important;
    width: 100%; height: 100%; min-height: 48px; padding: 4px 0 !important; border-radius: 0 !important;
  }}
  .st-key-gnav_links [data-testid="stPageLink"] a :is(p, span) {{ color: var(--ink2) !important; opacity: 1; font-size: 11px !important; font-weight: 500 !important; line-height: 1.2; }}
  .st-key-gnav_links [data-testid="stPageLink"] a [data-testid="stIconMaterial"] {{ display: block; font-size: 24px !important; line-height: 1; color: var(--ink2) !important; }}
  .st-key-gnav_links [data-testid="stPageLink"] a [data-testid="stMarkdownContainer"] {{ margin: 0 !important; }}
  [class*="st-key-nl_on_"] [data-testid="stPageLink"] a :is(p, span),
  [class*="st-key-nl_on_"] [data-testid="stPageLink"] a [data-testid="stIconMaterial"] {{ color: var(--link) !important; font-weight: 600 !important; }}
  .block-container {{ padding-top: 56px !important; padding-bottom: calc(96px + env(safe-area-inset-bottom)) !important; }}
  /* what the keyboard focuses, or a link jumps to, is scrolled clear of both bars (WCAG 2.4.11) */
  [data-testid="stMain"] {{ scroll-padding: 64px 0 calc(72px + env(safe-area-inset-bottom)); }}
  /* 44px targets: the round controls keep their size and reach further than they show */
  .st-key-gnav_actions {{ gap: 4px !important; }}
  .st-key-gnav .st-key-nav_add button, .st-key-acct [data-testid="stPopoverButton"] {{ position: relative; }}
  .st-key-gnav .st-key-nav_add button {{ height: 36px; min-height: 36px !important; }}
  .st-key-gnav .st-key-nav_add button::before, .st-key-acct [data-testid="stPopoverButton"]::before {{ content: ""; position: absolute; inset: -4px; }}
  .st-key-gnav .st-key-nav_theme .stButton > button {{ width: 44px; height: 44px; min-height: 44px !important; }}
  .st-key-gnav .st-key-nav_theme .stButton > button span {{ font-size: 22px !important; }}
  .st-key-acct [data-testid="stPopoverButton"] {{ width: 36px; height: 36px; min-height: 36px !important; }}
  .st-key-acct [data-testid="stPopoverButton"] p {{ font-size: 15px !important; }}
  /* toasts rise above the tab bar instead of covering it */
  [data-testid="stToastContainer"] {{ bottom: calc(64px + env(safe-area-inset-bottom)) !important; }}
}}
@media (max-width: 560px) {{
  .st-key-gnav .st-key-nav_add button p {{ font-size: 0 !important; }}
  .st-key-gnav .st-key-nav_add button {{ width: 36px; padding: 0 !important; border-radius: 50% !important; }}
  .st-key-gnav .st-key-nav_add button p::after {{ content: "+"; font-size: 22px; line-height: 1; }}
  .s3 {{ grid-column: span 12; }}
  .tile {{ padding: 28px !important; }}
  .bento.stats {{ gap: 12px; }}
  .bento.stats > .tile {{ grid-column: span 6; padding: 20px 20px 20px !important; border-radius: 22px !important; }}
  .bento.stats > .tile:last-child:nth-child(odd) {{ grid-column: span 12; }}
  .bento.stats .tile-label {{ font-size: 15px; }}
  .bento.stats .tile-value {{ font-size: min(28px, calc(100cqi / (var(--n, 6) * .6))); margin-top: 8px; }}
  .bento.stats .tile-foot {{ font-size: 13px; }}
  .tile-value {{ font-size: min(34px, calc(100cqi / (var(--n, 6) * .6))); }}
  [class*="st-key-band_"] {{ padding: 0 0 40px !important; }}
  [class*="st-key-band_plain_hero"] {{ padding: 24px 0 24px !important; }}
  .st-key-page_head, .st-key-cta_row {{ flex-wrap: wrap !important; }}
  .st-key-page_head {{ gap: 16px !important; align-items: flex-start !important; }}
  .hero-sub {{ font-size: 17px !important; }}
  .st-key-txlist {{ padding: 4px 16px 8px !important; }}
  .tile {{ border-radius: 18px !important; }}
  /* the period switch spans the column instead of running past it */
  .st-key-section_row > div:has(.st-key-tx_range), .st-key-tx_range {{ flex: 1 0 100% !important; }}
  .st-key-tx_range [data-testid="stElementContainer"], .st-key-tx_range [data-testid="stButtonGroup"],
  .st-key-tx_range [data-testid="stButtonGroup"] > div {{ width: 100% !important; max-width: none !important; }}
  .st-key-tx_range [data-testid="stButtonGroup"] button {{ flex: 1 1 auto; padding: 8px 8px !important; }}
}}
/* ================================================================ motion
   An app screen keeps still: every page is whole the moment it loads.
   Motion only answers what you do: a press, a dialog, a month opening. */
.sr-only {{ position: absolute !important; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0; }}
.meter-note {{ font-size: 12px; font-weight: 500; color: var(--ink3); margin-top: 2px; }}
.meter-note.up {{ color: var(--negative); }}
.meter-note.down {{ color: var(--positive); }}
.st-key-tile_months .js-plotly-plot .plotly .nsewdrag {{ cursor: pointer !important; }}
.st-key-an_head {{ flex-wrap: nowrap !important; justify-content: space-between; }}
.st-key-an_head > div:first-child {{ flex: 1 1 auto; }}
/* data pages: a short opening so the numbers start above the fold */
[class*="st-key-band_plain_hero_compact"] {{ padding: 40px 0 32px !important; }}
/* ---------- analytics: month panel rows (click to open) ---------- */
[class*="st-key-mdrow_"] {{ position: relative; border-radius: 18px; transition: background .35s var(--ease); margin: 0 -16px; padding: 0 16px; }}
[class*="st-key-mdrow_"]:not(:has(.md-cat.open)):hover {{ background: color-mix(in srgb, var(--ink) 4%, transparent); }}
/* The row's button covers the category line only, not its open expenses. The line's height is fixed
   by its grid: 12 + 20 + 6 + 16 + 12 (on a phone with a note, 12 + 20 + 4 + 10 + 4 + 16 + 12). */
[class*="st-key-mdrow_"] {{ --row-h: 66px; }}
[class*="st-key-mdrow_"] [data-testid="stElementContainer"]:has(.stButton) {{ position: absolute !important; inset: 0 0 auto 0 !important; z-index: 2;
  margin: 0 !important; width: 100% !important; max-width: none !important; height: var(--row-h) !important; }}
[class*="st-key-mdrow_"] .stButton, [class*="st-key-mdrow_"] .stButton > button {{ width: 100% !important; height: 100% !important; }}
[class*="st-key-mdrow_"] .stButton > button {{ background: transparent !important; border: 0 !important; box-shadow: none !important; border-radius: 18px !important; cursor: pointer; }}
[class*="st-key-mdrow_"] .stButton > button * {{ opacity: 0 !important; }}
[class*="st-key-mdrow_"] .stButton > button:focus-visible {{ outline: 2px solid var(--link) !important; outline-offset: 2px; }}
.meter-row .row-chev {{ color: var(--ink3); display: grid; place-items: center; transition: transform .45s cubic-bezier(.32,.72,0,1), color .3s; }}
.md-cat.open .row-chev {{ transform: rotate(90deg); color: var(--ink); }}
.md-cat.open .cat-icon {{ transform: scale(1.08); }}
.md-cat .cat-icon {{ transition: transform .45s cubic-bezier(.32,.72,0,1); }}
.md-cat.dim .cat-line {{ opacity: .45; }}
[class*="st-key-mdrow_"]:has(.md-cat.open) {{ background: color-mix(in srgb, var(--ink) 5%, transparent); }}
/* The expenses: folded away until opened. Above the row's invisible button, so a click on them
   doesn't close the row; hidden from screen readers once folded. */
.de-wrap {{ position: relative; z-index: 3; overflow: hidden; max-height: 0; visibility: hidden; transition: visibility 0s linear .4s; }}
.md-cat.open .de-wrap {{ max-height: none; visibility: visible; transition: none; }}
.de {{ padding: 4px 32px 12px 52px; }}       /* amounts end where the row's amount ends, before the chevron */
.de-day {{ display: grid; grid-template-columns: 44px 1fr; gap: 12px; padding: 12px 0; border-top: 1px solid var(--hair); }}
.de-day:first-child {{ border-top: 0; }}
.de-date {{ display: flex; flex-direction: column; align-items: center; line-height: 1.1; }}
.de-date b {{ font-family: var(--display); font-size: 20px; font-weight: 600; color: var(--ink); font-variant-numeric: tabular-nums; }}
.de-date span {{ font-size: 12px; font-weight: 500; color: var(--ink3); }}
.de-item {{ display: grid; grid-template-columns: 1fr auto auto; gap: 12px; align-items: baseline; padding: 4px 0; font-size: 15px; color: var(--ink); }}
.de-item b {{ font-weight: 600; font-variant-numeric: tabular-nums; }}
.de-pay {{ font-size: 12px; color: var(--ink3); white-space: nowrap; }}
.md-hint {{ font-size: 13px; color: var(--ink3); margin: 4px 0 0; }}
.md-stats {{ display: flex; gap: 36px; flex-wrap: wrap; margin: 20px 0 8px; }}
.md-stat b {{ display: block; font-family: var(--display); font-size: 24px; font-weight: 600; color: var(--ink); letter-spacing: -.01em; font-variant-numeric: tabular-nums; }}
.md-stat span {{ font-size: 13px; color: var(--ink2); }}

/* ---------- forecast ---------- */
.fc-figs {{ display: flex; flex-wrap: wrap; gap: 16px 44px; margin: 8px 0 20px; }}
.fc-fig b {{ display: block; font-family: var(--display); font-size: 28px; font-weight: 600; letter-spacing: -.015em; color: var(--ink); font-variant-numeric: tabular-nums; }}
.fc-fig span {{ font-size: 13px; color: var(--ink2); }}
.fc-fig.lead b {{ color: var(--accent); }}
.fc-legend {{ display: flex; flex-wrap: wrap; gap: 8px 24px; font-size: 13px; color: var(--ink2); margin-top: 8px; }}
.fc-legend i {{ display: inline-block; width: 18px; height: 10px; border-radius: 3px; margin-right: 8px; vertical-align: -1px; }}
.cmp-row {{ display: grid; grid-template-columns: 36px 1fr minmax(120px, auto); gap: 16px; align-items: center; padding: 12px 0; }}
.meter.cmp {{ position: relative; overflow: visible; height: 8px; }}
.meter.cmp i {{ border-radius: 999px; }}
.meter.cmp b {{ position: absolute; top: -4px; width: 2px; height: 16px; border-radius: 2px; background: var(--ink); transform: translateX(-1px); opacity: .7; }}
.learn {{ max-width: 560px; margin: 0; }}
.st-key-fc_wait_actions, .st-key-in_wait_actions {{ margin-top: 20px; }}
/* what a page's figures come from: a source line under the headline, quiet but readable */
[data-testid="stMarkdownContainer"] p.basis {{ font-size: 13px; color: var(--ink2); margin: 8px 0 0; }}
/* "Add past expenses": where you are, at the top of the window */
[data-testid="stMarkdownContainer"] p.add-past {{ font-size: 14px; line-height: 1.45; color: var(--ink2); margin: -4px 0 4px; max-width: 46ch; }}
.learn-bar {{ height: 8px; border-radius: 999px; background: color-mix(in srgb, var(--ink) 8%, transparent); overflow: hidden; margin: 24px 0 12px; max-width: 360px; }}
.learn-bar i {{ display: block; height: 100%; border-radius: inherit; background: var(--accent); width: calc(var(--f) * 100%);
}}
.next-card {{ display: flex; align-items: center; gap: 24px; flex-wrap: wrap; }}
.next-card .big {{ font-family: var(--display); font-size: 40px; font-weight: 600; letter-spacing: -.02em; color: var(--ink); font-variant-numeric: tabular-nums; }}
.in-tile {{ max-width: none; margin: 0; }}
.in-row {{ display: grid; grid-template-columns: 36px 1fr; gap: 16px; align-items: start; padding: 12px 0; }}
.in-row + .in-row {{ border-top: 1px solid var(--hair); }}
.in-say {{ font-size: 17px; font-weight: 600; color: var(--ink); letter-spacing: -.022em; }}
.in-say .meter-note {{ font-size: 17px; font-weight: 600; margin-left: 2px; font-variant-numeric: tabular-nums; }}
.in-why {{ font-size: 14px; color: var(--ink2); margin-top: 4px; line-height: 1.45; }}
.meter-note.likely {{ color: var(--ink2); }}
.nc-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 20px 24px; margin-top: 28px; padding-top: 24px; border-top: 1px solid var(--hair); }}
.nc-item {{ display: flex; gap: 12px; align-items: flex-start; }}
.nc-name {{ font-size: 13px; color: var(--ink2); }}
.nc-amt {{ font-size: 19px; font-weight: 600; color: var(--ink); font-variant-numeric: tabular-nums; margin-top: 2px; }}
.nc-rng {{ font-size: 12px; color: var(--ink3); margin-top: 2px; font-variant-numeric: tabular-nums; }}
.next-card .range {{ font-size: 15px; color: var(--ink2); line-height: 1.5; }}

/* ---------- how you pay: wallet cards ---------- */
.pay-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 16px; }}
.pay-card {{ position: relative; overflow: hidden; border-radius: 24px; padding: 24px 24px 20px; min-height: 196px; display: flex; flex-direction: column;
  background: var(--card); }}
.pay-card.lead {{ grid-column: span 2; }}
.pc-top {{ display: flex; align-items: center; gap: 12px; }}
.pc-icon {{ width: 36px; height: 36px; border-radius: 11px; display: grid; place-items: center; color: var(--ink);
  background: color-mix(in srgb, var(--ink) 8%, transparent); }}
.pc-name {{ font-size: 16px; font-weight: 600; color: var(--ink); letter-spacing: -.01em; }}
.pc-share {{ margin-left: auto; font-size: 14px; font-weight: 600; color: var(--ink2); font-variant-numeric: tabular-nums; }}
.pc-amt {{ font-family: var(--display); font-size: 34px; font-weight: 600; letter-spacing: -.02em; color: var(--ink); margin-top: 20px; font-variant-numeric: tabular-nums; }}
.pay-card.lead .pc-amt {{ font-size: 44px; }}
.pc-bar {{ height: 4px; border-radius: 999px; background: color-mix(in srgb, var(--ink) 8%, transparent); margin: 12px 0 16px; overflow: hidden; }}
.pc-bar i {{ display: block; height: 100%; width: calc(var(--f) * 100%); min-width: 4px; border-radius: inherit; background: var(--ink);
}}
.pc-foot {{ margin-top: auto; display: flex; justify-content: space-between; align-items: flex-end; gap: 12px; font-size: 13px; color: var(--ink2); line-height: 1.45; }}
.pc-foot span {{ white-space: nowrap; }}
.pc-foot .spark {{ width: 88px; height: 32px; }}
.pay-card.lead .pc-foot .spark {{ width: 180px; height: 44px; }}
.spark {{ flex: 0 0 auto; overflow: visible; }}
@media (max-width: 640px) {{
  .pay-card.lead {{ grid-column: auto; }}
  /* a phone: name and amount; the bar under both; then the note, with the share at its right end */
  .cat-line, .cat-line.noted, .cat-line.noted-short {{ grid-template-columns: 30px minmax(0, 1fr) 72px; column-gap: 12px;
    grid-template-rows: 20px 10px 16px; row-gap: 4px; grid-template-areas: "icon name amt" "icon bar bar" "icon note note"; }}
  .cat-line.chev, .cat-line.chev.noted, .cat-line.chev.noted-short {{ grid-template-columns: 30px minmax(0, 1fr) 72px 10px;
    grid-template-areas: "icon name amt chev" "icon bar bar chev" "icon note note chev"; }}
  .cat-line > .meter-name {{ padding-right: 0; }}
  .cat-line > .meter-share {{ grid-area: note; justify-self: end; font-size: 12px; line-height: 16px; }}
  .cat-line > .meter-note {{ text-align: left; font-size: 11px; padding-right: 44px; }}
  [class*="st-key-mdrow_"] {{ --row-h: 78px; }}
  .stVerticalBlock[class*="st-key-an_detail_"] {{ padding: 24px 20px 20px !important; }}   /* beats the rule further down */
  /* an expense: its payment method goes under its description, so neither wraps */
  .de-item {{ grid-template-columns: minmax(0, 1fr) auto; grid-template-areas: "desc amt" "pay amt"; row-gap: 0; align-items: center; }}
  .de-item > span:first-child {{ grid-area: desc; }}
  .de-item > .de-pay {{ grid-area: pay; }}
  .de-item > b {{ grid-area: amt; }}
  .cat-line > .cat-icon {{ width: 30px !important; height: 30px !important; }}
  .meter-row .meter-name {{ font-size: 14px; gap: 8px; }}
  .meter-row .meter-amt {{ min-width: 0; font-size: 14px; }}
  .meter-row .meter-note {{ font-size: 11px; }}
  .cmp-row {{ grid-template-columns: 30px 1fr auto; gap: 12px; }}
  .cmp-row .cat-icon {{ width: 30px !important; height: 30px !important; }}
  .md-stats {{ gap: 16px 28px; }}
  .md-stat b {{ font-size: 20px; }}
  .de {{ padding: 0 22px 8px 0; }}
}}
.cmp-row .meter-name {{ flex-wrap: wrap; gap: 2px 12px; }}
.md-oneoff {{ align-items: flex-start; }}
.md-oneoff i {{ flex: 0 0 auto; margin-top: 4px; }}

/* ---------- analytics: month by month ---------- */
.month-hint {{ color: var(--ink2); font-size: 14px; margin: 2px 0 0; }}
[class*="st-key-an_detail_"] {{
  background: var(--alt) !important; border-radius: 28px !important; padding: 32px 32px 28px !important; margin-top: 4px;
  transform-origin: 50% 0; animation: openUp .7s cubic-bezier(.32,.72,0,1) both; }}
[class*="st-key-band_alt"] [class*="st-key-an_detail_"] {{ background: var(--tile) !important; }}
@keyframes openUp {{ from {{ opacity: 0; transform: translateY(16px) scale(.985); }} }}
.fx-ghost {{ position: fixed; z-index: 999; pointer-events: none; will-change: left, top, width, height, border-radius; }}
[class*="st-key-an_detail_"].fx-morph, [class*="st-key-an_detail_"].fx-morph > div {{ animation: none !important; }}
[class*="st-key-an_detail_"] > div {{ animation: rise .7s var(--ease) both; }}
[class*="st-key-an_detail_"] > div:nth-child(2) {{ animation-delay: .08s; }}
[class*="st-key-an_detail_"] > div:nth-child(3) {{ animation-delay: .16s; }}
.md-title {{ font-family: var(--display); font-size: 30px; font-weight: 600; letter-spacing: -.02em; color: var(--ink); line-height: 1.1; }}
.md-sub {{ font-size: 16px; color: var(--ink2); margin-top: 8px; line-height: 1.45; }}
.md-sub b {{ color: var(--ink); font-weight: 600; }}
.md-label {{ font-size: 15px; font-weight: 600; color: var(--ink); margin: 8px 0 12px; letter-spacing: -.01em; }}
/* what the category changes are against, right under the label (one-month periods) */
.md-hint.md-against {{ margin: -8px 0 12px; }}
.cal {{ display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 8px; max-width: 360px; }}
.cal-h {{ font-size: 11px; font-weight: 600; color: var(--ink3); text-align: center; padding-bottom: 2px; }}
.cal-d {{ aspect-ratio: 1; border-radius: 10px; display: grid; place-items: center; font-size: 12px; font-variant-numeric: tabular-nums;
  /* a day's number a shade darker than --ink2: on the cell's own tint --ink2 only reaches 4.2:1 */
  color: color-mix(in srgb, var(--ink2) 70%, var(--ink)); background: color-mix(in srgb, var(--c) calc(var(--lv) * 85%), color-mix(in srgb, var(--ink) 5%, transparent));
  animation: calIn .45s var(--ease) both; animation-delay: calc(var(--i) * 12ms + .15s); }}
.cal-d.cal-spent {{ font-weight: 600; }}   /* its colour is set per day, for that day's shade */
.cal-d {{ cursor: pointer; transition: background-color .4s var(--ease), color .4s var(--ease); }} .cal-d.picked {{ outline: 2px solid var(--ink); outline-offset: 1px; }}
/* Beside a long list of one category's expenses, its calendar stays in view under the nav. The
   sticky box is Streamlit's wrapper, the one whose parent spans the whole column. */
@media (min-width: 641px) {{ [data-testid="stLayoutWrapper"]:has(> [class*="st-key-mdcal_"]) {{ position: sticky; top: 72px; }} }}
.cal-future {{ opacity: .35; }}
.cal-top {{ box-shadow: 0 0 0 2px var(--c); }}
@keyframes calIn {{ from {{ opacity: 0; transform: scale(.6); }} }}
.md-oneoff {{ display: inline-flex; gap: 8px; align-items: center; font-size: 13px; color: var(--ink2); margin-top: 12px; }}
.md-oneoff i {{ width: 14px; height: 10px; border-radius: 3px; display: inline-block;
  background: repeating-linear-gradient(-45deg, var(--c) 0 2px, transparent 2px 5px); box-shadow: inset 0 0 0 1px var(--c); }}
.st-key-an_list {{ max-height: 440px; overflow-y: auto; margin-top: 4px; }}
@media (prefers-reduced-motion: reduce) {{
  [class*="st-key-an_detail_"], [class*="st-key-an_detail_"] > div, .cal-d {{ animation: none !important; }} }}
@keyframes rise {{ from {{ opacity: 0; transform: translateY(8px); }} }}

/* While the page reruns, Streamlit greys out every element at once. Ours rerun in a fraction of a
   second, so that was a grey flash on every click. Now nothing greys unless a rerun takes over a second. */
/* (Through filter, not opacity or animation: the month panel's content has its own opacity animation,
   and replacing it restarts it when the rerun ends.) */
[data-testid="stElementContainer"][data-stale="true"] {{ opacity: 1 !important; filter: opacity(.5); transition: filter .4s ease-in 1s; }}

/* responses to what you do */
.stButton > button:active, .stFormSubmitButton > button:active, [data-testid="stPageLink"] a:active {{ transform: scale(.96); }}
.stButton > button, .stFormSubmitButton > button, [data-testid="stPageLink"] a {{ transition: background .25s var(--ease), color .25s var(--ease), border-color .25s var(--ease), transform .2s var(--ease) !important; }}
[data-testid="stButtonGroup"] button {{ transition: background .3s var(--ease), border-color .3s var(--ease), color .3s var(--ease) !important; }}
@keyframes pop {{ from {{ opacity: 0; transform: translateY(8px) scale(.98); }} }}
[data-testid="stDialog"] [role="dialog"] {{ animation: pop .28s var(--ease) both; }}
@keyframes toast {{ from {{ opacity: 0; transform: translateY(8px); }} }}
[data-testid="stToast"] {{ animation: toast .25s var(--ease) both; }}
.tx {{ transition: background-color .25s var(--ease), opacity 1s var(--ease), transform 1s var(--ease); border-radius: 0; }}
.tx:hover {{ background: color-mix(in srgb, var(--ink) 3%, transparent); }}

/* light / dark fades rather than snaps */
html, body, .stApp, [data-testid="stMain"], [class*="st-key-band_"], .tile, [class*="st-key-tile"], .st-key-gnav,
.hero-title, .sec-title, .tile-value, .tile-label, .tx-title, .tx-amt {{
  transition-property: background-color, box-shadow, color;
  transition-duration: .3s; transition-timing-function: var(--ease);
}}
.st-key-gnav.fx-scrolled {{ box-shadow: 0 1px 0 var(--hair); }}
[class*="st-key-navadd_"] {{ transition: opacity .45s var(--ease), transform .3s var(--ease), visibility 0s; }}
html.js.before-hero .st-key-navadd_overview {{
  opacity: 0; transform: translateY(-6px) scale(.9); visibility: hidden; pointer-events: none;
  transition: opacity .3s var(--ease), transform .3s var(--ease), visibility 0s .3s;
}}
.st-key-fxhost {{ position: absolute !important; width: 0 !important; height: 0 !important; overflow: hidden; }}

/* ---------- the total line ----------
   Each page leads with its one figure, set large, and the sentence beneath says what it means.
   Figures are set like a printed price: ₹ and paise smaller than the rupees, which read first. */
/* Streamlit sizes every h1 and h2 itself (44px and 36px), above a class: these need !important */
.stApp .hero-title {{ font-size: clamp(26px, 2.6vw, 30px) !important; line-height: 1.15 !important; letter-spacing: -.008em; }}
.total {{ margin: 28px 0 0; }}
.stApp .total-label {{ font-size: 15px !important; font-weight: 500; line-height: 1.35; color: var(--ink2) !important; margin: 0 0 8px !important; max-width: 60ch; }}
.stApp .total-fig {{ display: inline-block; margin: 0 !important; padding: 0; font-family: var(--display); font-weight: 600;
  font-size: clamp(44px, 5.6vw, 64px) !important; line-height: 1 !important; letter-spacing: -.028em; color: var(--ink) !important;
  font-variant-numeric: tabular-nums; white-space: nowrap; }}
.has-total .hero-sub {{ font-size: 17px !important; margin-top: 16px !important; }}
.stApp .hero-kicker {{ color: var(--ink2) !important; }}
.md-title {{ font-size: 24px; letter-spacing: -.012em; }}
/* line-height 1: the raised ₹ and paise stay inside the figure's line instead of making it taller */
.cur, .paise {{ font-weight: 500; color: var(--ink2); letter-spacing: 0; line-height: 1; }}
.cur {{ font-size: .56em; vertical-align: .6em; margin-right: .04em; }}
.paise {{ font-size: .5em; vertical-align: .74em; margin-left: .04em; }}

/* sections: a hairline above, and a heading a step below the page's title */
[class*="st-key-band_"]:has(.sec-head) {{ border-top: 1px solid var(--hair); padding-top: 24px !important; }}
.stApp .sec-title {{ font-size: 20px !important; line-height: 1.3 !important; letter-spacing: -.004em; }}

/* a row of figures sits on the page, parted by hairlines, instead of a box for each */
.bento.stats {{ gap: 0; }}
.bento.stats > .tile {{ background: transparent !important; border-radius: 0 !important; padding: 0 24px !important;
  border-left: 1px solid var(--hair); }}
.bento.stats > .tile:first-child {{ padding-left: 0 !important; border-left: 0; }}
.bento.stats .tile-value {{ font-size: min(30px, calc(100cqi / (var(--n, 6) * .6))); line-height: 36px; }}
/* a name in place of a figure keeps the figures' line, so every tile's small print starts level */
.bento.stats .tile-value.word {{ font-size: max(16px, min(24px, calc(100cqi / (var(--n, 6) * .56)))); line-height: 36px; }}
/* the colour dot hangs in the gutter, so the label starts on the same line as its figure */
.bento.stats > .tile:not(:first-child) .tile-label .dot {{ margin-left: -16px; }}
/* what a total is made of sits under it, on the page */
.tile.flat {{ background: transparent !important; padding: 0 !important; border-radius: 0 !important; }}

/* insight cards: a sentence, not a headline */
.tile-title {{ font-size: 19px; line-height: 1.3; letter-spacing: -.004em; margin-top: 16px; }}
.tile-body {{ font-size: 15px; line-height: 1.5; letter-spacing: 0; }}

@media (max-width: 860px) {{
  .bento.stats {{ row-gap: 20px; }}
  .bento.stats > .tile:nth-child(odd) {{ padding-left: 0 !important; border-left: 0; }}
  .bento.stats > .tile:nth-child(odd) .tile-label .dot {{ margin-left: 0; }}
}}
@media (max-width: 560px) {{
  .bento.stats .tile-label .dot {{ display: none; }}   /* no gutter to hang it in */
  .bento.stats {{ gap: 20px 0; }}
  .bento.stats > .tile {{ padding: 0 0 0 16px !important; border-radius: 0 !important; }}
  .bento.stats > .tile:nth-child(odd) {{ padding-left: 0 !important; }}
  .bento.stats .tile-value {{ font-size: min(26px, calc(100cqi / (var(--n, 6) * .6))); }}
  .total {{ margin-top: 20px; }}
  .stApp .total-fig {{ font-size: clamp(32px, 11vw, 44px) !important; }}   /* ₹12,34,567.50 still fits a 320px screen */
  [class*="st-key-band_"]:has(.sec-head) {{ padding-top: 20px !important; }}
}}

@media (prefers-reduced-motion: reduce) {{
  [data-testid="stDialog"] [role="dialog"], [data-testid="stToast"], [class*="st-key-an_detail_"], [class*="st-key-an_detail_"] > div,
  .st-key-undo_bar {{ animation: none !important; }}
  /* and everything else, Streamlit's own spinners and menus included: nothing slides, nothing loops */
  *, *::before, *::after {{ transition-duration: 0s !important; animation-duration: .01ms !important;
    animation-iteration-count: 1 !important; scroll-behavior: auto !important; }}
}}
</style>
""",
        unsafe_allow_html=True,
    )


# ------------------------------------------------------------------- dialogs

def _add_key(name: str, n: int) -> str:
    return f"add_{name}_{n}"


def _guess_category(n: int) -> None:
    """When the description changes, suggest a category, unless the person already picked one."""
    s = st.session_state
    current = s.get(_add_key("cat", n))
    # Picked by hand (possibly in this same rerun, before this callback ran): leave it alone.
    if s.get(_add_key("cat_chosen", n)) or (current is not None and current != s.get(_add_key("cat_last_guess", n))):
        return
    guess = db.guess_category(user()["id"], s.get(_add_key("desc", n), ""))
    s[_add_key("cat", n)] = guess
    s[_add_key("cat_last_guess", n)] = guess
    s[_add_key("cat_guessed", n)] = guess is not None


def _category_chosen(n: int) -> None:
    st.session_state[_add_key("cat_chosen", n)] = True
    st.session_state[_add_key("cat_guessed", n)] = False


def _add_closed() -> None:
    """The Add dialog was dismissed (the close button, Esc, or a click outside it): it stays closed."""
    st.session_state.pop("add_open", None)


@st.dialog("New expense", on_dismiss=_add_closed)
def add_dialog():
    st.session_state.add_open = "add"
    _add_form(past=False)


@st.dialog("Add past expenses", on_dismiss=_add_closed)
def add_past_dialog():
    st.session_state.add_open = "past"
    _add_form(past=True)


def reopen_add() -> None:
    """When the connection drops and comes back, Streamlit reruns the whole page, and a dialog the page
    doesn't draw again closes, losing what was typed. An Add dialog that was open opens again, its fields
    as they were (they live in session state). Called before the nav, so it never opens twice in one run."""
    which = st.session_state.get("add_open")
    if which == "add":
        add_dialog()
    elif which == "past":
        add_past_dialog()


def add_past() -> None:
    """Open "Add past expenses" with fresh fields, dated yesterday to start with."""
    s = st.session_state
    s.add_nonce = s.get("add_nonce", 0) + 1
    s[_add_key("date", s.add_nonce)] = clock.today_date() - pd.Timedelta(days=1).to_pytimedelta()
    add_past_dialog()


def _past_progress(today) -> str:
    """Inside "Add past expenses": what a forecast still needs, in days and in how far back."""
    from ledger.domain.forecast import MIN_ACTIVE_DAYS, MIN_LOGGING_DAYS, readiness
    r = readiness(db.list_expenses(user()["id"]), today)
    if r["ready"]:
        return "That's enough for your forecast and insights. Add more, or close this to see them."
    cut = today - pd.Timedelta(days=MIN_LOGGING_DAYS - 1).to_pytimedelta()
    more = max(0, MIN_ACTIVE_DAYS - r["active"])
    back = r["first"] is None or r["first"].date() > cut
    back_to = clock.short_date(cut, clock.today()).replace(" ", "\u00a0")      # a date never splits over two lines
    if more and back:
        return f"For a forecast: {_plural(more, 'more day')} with expenses, going back to {back_to} or earlier."
    if more:
        return f"For a forecast: {_plural(more, 'more day')} with expenses."
    return f"For a forecast: something from {back_to} or earlier."


def _add_form(past: bool) -> None:
    """Category starts empty: it's either guessed from the description (and shown as a guess)
    or picked by hand. A default would silently file everything under one category. Paid with
    starts as the method used last time, and empty before the first expense, for the same reason.
    Enter in Amount moves on to Description; Enter in Description saves (the fx script below).

    "Add and start another" keeps the dialog open with fresh fields (5.5), keeping the date and
    payment method, which are usually the same for a run of expenses. Closing it then refreshes
    the page behind (on_dismiss reruns it) so those expenses show up.

    past: "Add past expenses", for catching up on what you spent before you started. It starts on
    yesterday, keeps going after each one (Enter adds and starts another), and says what a forecast
    still needs, since those dates count in full."""
    n = st.session_state.get("add_nonce", 0)    # fresh fields for every new expense
    today = clock.today_date()
    flash = st.session_state.pop("add_flash", None)
    if flash:
        st.markdown(f'<p class="add-flash" role="status">{html.escape(flash)}</p>', unsafe_allow_html=True)
    if past:
        intro = "" if flash else "Start with yesterday and work back. The date stays as you go. "
        st.markdown(f'<p class="add-past">{intro}{_past_progress(today)}</p>', unsafe_allow_html=True)
    # A text field, not a number field: a number field quietly empties itself when what you typed is
    # over its limit or negative, and can't take "1,850". What you type stays; saving says what's wrong.
    amount = st.text_input("Amount (₹)", placeholder="0", max_chars=20, key=_add_key("amount", n))
    slots = {"amount": st.empty()}      # a problem shows right under the field it's about
    description = st.text_input("Description", placeholder="e.g. Coffee with Aarav", max_chars=db.MAX_DESCRIPTION,
                                key=_add_key("desc", n), on_change=_guess_category, args=(n,))
    # Paid with starts as the method you used last time. For your very first expense it starts empty:
    # a preset would quietly mark everything as paid that way and make "How you pay" untrue.
    pay_key = _add_key("pay", n)
    if pay_key not in st.session_state:
        st.session_state[pay_key] = db.last_payment_method(user()["id"])
    # The categories you used last come first, the rest in their usual order. Fixed for the life of
    # these fields, so the list doesn't reshuffle under you while the dialog is open.
    order_key = _add_key("cat_order", n)
    if order_key not in st.session_state:
        recent = db.recent_categories(user()["id"])
        st.session_state[order_key] = recent + [c for c in CATEGORIES if c not in recent]
    c1, c2 = st.columns(2)
    with c1:
        st.selectbox("Category", st.session_state[order_key], index=None, placeholder="Choose a category",
                     key=_add_key("cat", n), on_change=_category_chosen, args=(n,))
        slots["category"] = st.empty()
    with c2:
        payment = st.selectbox("Paid with", PAYMENT_METHODS, index=None, placeholder="Choose one", key=pay_key)
        slots["payment"] = st.empty()
    # Full width and always there (empty until there's a guess), so the form doesn't jump as you type.
    guessed = st.session_state.get(_add_key("cat_guessed", n))
    hint = "Category guessed from the description" if guessed else ""      # short: one line on a phone too
    st.markdown(f'<p class="field-hint add-hint">{hint}</p>', unsafe_allow_html=True)
    # Today (yesterday for past expenses) unless a date was carried over (set in state, so no value= here).
    st.session_state.setdefault(_add_key("date", n), today - pd.Timedelta(days=1).to_pytimedelta() if past else today)
    when = st.date_input("Date", max_value=today, format="DD/MM/YYYY", key=_add_key("date", n))
    slots["date"] = st.empty()
    with st.container(horizontal=True, gap="small", key="add_actions"):
        if past:                                # catching up: carrying on is the main action
            done = st.button("Add and close", width="stretch", key="add_submit")
            another = st.button("Add and start another", type="primary", width="stretch", key="add_another")
        else:
            another = st.button("Add and start another", width="stretch", key="add_another")
            done = st.button("Add expense", type="primary", width="stretch", key="add_submit")
    if done or another:
        category = st.session_state.get(_add_key("cat", n))
        if not category:
            category = db.guess_category(user()["id"], description)   # typed and clicked straight away
        # Every problem at once, each under its own field, so one save shows all there is to fix.
        problems = {}
        if not category:
            problems["category"] = "Choose a category."
        if not payment:
            problems["payment"] = "Choose how you paid."
        try:
            db.validate_expense(amount, category or CATEGORIES[0], description, when,
                                payment or PAYMENT_METHODS[0], today=today)
        except ValueError as e:
            problems[getattr(e, "field", "")] = str(e)
        if not problems:
            try:
                db.add_expense(user()["id"], amount, category, description, when, payment, today=today)
            except ValueError as e:
                problems[getattr(e, "field", "")] = str(e)
        if problems:
            for field, text in problems.items():
                field_error(slots.get(field), text)
            return
        rupees = db.to_paise(amount) / 100
        st.session_state.add_nonce = n + 1
        if another:
            st.session_state[_add_key("pay", n + 1)] = payment
            st.session_state[_add_key("date", n + 1)] = when
            on = f" on {clock.short_date(pd.Timestamp(when), clock.today())}" if past else ""
            st.session_state.add_flash = f"Added {money(rupees, None)} to {category}{on}. Next one:"
            try:
                st.rerun(scope="fragment")      # only the dialog: it stays open with fresh fields
            except st.errors.StreamlitAPIException:
                st.rerun()                      # called outside a fragment run (tests)
        st.session_state.toast = f"Added {money(rupees, None)} to {category}"
        st.session_state.pop("add_open", None)     # saved and closing: don't reopen it
        st.rerun()


@st.dialog("Delete this expense?")
def confirm_delete(row: dict):
    """Ask before deleting one expense, showing exactly which one."""
    st.markdown(
        f'<div class="del-card">{tx_row_html(row)}</div>'
        f'<p class="del-note">It will be removed from your history and totals.</p>',
        unsafe_allow_html=True,
    )
    with st.container(horizontal=True, gap="small", key="del_actions"):
        if st.button("Cancel", key="del_cancel", width="stretch"):
            st.rerun()
        if st.button("Delete", key="del_confirm", type="primary", width="stretch"):
            if not db.delete_expense(user()["id"], int(row["id"])):
                st.error("This expense was already deleted. Close this and the list will update.")
                return
            st.session_state.last_deleted = {"id": int(row["id"]), **{k: row[k] for k in FIELDS}}
            st.session_state.pop("last_edited", None)
            st.session_state.pop("last_moved", None)
            st.rerun()


FIELDS = ("amount", "category", "description", "date", "payment_method")


def _same(a: dict, b: dict) -> bool:
    return (round(float(a["amount"]), 2) == round(float(b["amount"]), 2) and a["category"] == b["category"]
            and (a["description"] or "").strip() == (b["description"] or "").strip()
            and pd.Timestamp(a["date"]).date() == pd.Timestamp(b["date"]).date() and a["payment_method"] == b["payment_method"])


@st.dialog("Edit expense")
def edit_dialog(row: dict):
    """The add form, filled in with this expense; saves over it."""
    cat_i = CATEGORIES.index(row["category"]) if row["category"] in CATEGORIES else CATEGORIES.index("Other")
    pay_i = PAYMENT_METHODS.index(row["payment_method"]) if row["payment_method"] in PAYMENT_METHODS else 0
    with st.form("edit_form", border=False):
        amount = st.text_input("Amount (₹)", value=amount_text(row["amount"]), max_chars=20,
                               key=f"edit_amount_{int(row['id'])}")
        slots = {"amount": st.empty()}
        description = st.text_input("Description", value=row["description"] or "", max_chars=db.MAX_DESCRIPTION,
                                    placeholder="e.g. Coffee with Aarav", key=f"edit_description_{int(row['id'])}")
        c1, c2 = st.columns(2)
        category = c1.selectbox("Category", CATEGORIES, index=cat_i, key=f"edit_category_{int(row['id'])}")
        payment = c2.selectbox("Paid with", PAYMENT_METHODS, index=pay_i, key=f"edit_payment_{int(row['id'])}")
        when = st.date_input("Date", value=pd.Timestamp(row["date"]).date(), max_value=clock.today_date(),
                             format="DD/MM/YYYY", key=f"edit_date_{int(row['id'])}")
        slots["date"] = st.empty()
        if st.form_submit_button("Save changes", type="primary", width="stretch"):
            try:
                rupees = db.to_paise(amount) / 100
                new = {"amount": rupees, "category": category, "description": description, "date": when,
                       "payment_method": payment}
                if _same(new, row):
                    st.rerun()   # nothing changed: just close
                ok = db.update_expense(user()["id"], int(row["id"]), amount, category, description, when, payment,
                                       today=clock.today_date())
            except ValueError as e:
                field_error(slots.get(getattr(e, "field", "")), str(e))
                return
            if not ok:
                st.error("This expense no longer exists. Close this and the list will update.")
                return
            st.session_state.last_edited = {"id": int(row["id"]), **{k: row[k] for k in FIELDS},
                                            "name": (description.strip() or category)}
            st.session_state.pop("last_deleted", None)
            st.session_state.pop("last_moved", None)
            st.rerun()
    with st.container(key="edit_delete_row", horizontal=True, horizontal_alignment="center"):
        if st.button("Delete expense", key="edit_delete", type="tertiary", icon=":material/delete:"):
            st.session_state.pending_delete = row     # expense_list opens the confirmation on the next run
            st.rerun()


def field_error(slot, text: str) -> None:
    """A problem, in the negative colour, right under its field. Without a slot (a problem that
    belongs to no single field) it's a normal error where the code is."""
    if slot is None:
        st.error(text)
    else:
        slot.markdown(f'<p class="field-error" role="alert">{html.escape(text)}</p>', unsafe_allow_html=True)


def amount_text(rupees: float) -> str:
    """An amount as it goes back into a text field: 1850, 180.5 is 180.50."""
    return f"{rupees:.0f}" if float(rupees).is_integer() else f"{rupees:.2f}"


def _undo_edit() -> None:
    r = st.session_state.pop("last_edited", None)
    if r and db.update_expense(user()["id"], r["id"], *(r[k] for k in FIELDS)):
        st.session_state.toast = f"Changes to {plain(r['description'] or r['category'])} undone"


def _undo_delete() -> None:
    r = st.session_state.pop("last_deleted", None)
    if r and db.restore_expense(user()["id"], r["id"]):   # the same expense comes back, not a copy
        st.session_state.toast = f"Restored {plain(r['description'] or r['category'])}"


def _undo_move() -> None:
    """Put the expenses moved to the newer categories back, and offer the move again."""
    m = st.session_state.pop("last_moved", None)
    if m:
        back = db.move_to_category(user()["id"], m["old"])
        db.set_categories_review_done(user()["id"], False)
        st.session_state.toast = f"Moved {back} expense{'s' if back != 1 else ''} back"


def undo_bar() -> None:
    """After a delete, an edit or a move: a slim bar saying what changed, with Undo."""
    deleted, edited = st.session_state.get("last_deleted"), st.session_state.get("last_edited")
    moved = st.session_state.get("last_moved")
    if not (deleted or edited or moved):
        return
    with st.container(key="undo_bar", horizontal=True, vertical_alignment="center", gap="small"):
        if moved:
            st.markdown(f'<p class="undo-text">Moved <b>{moved["n"]} expense{"s" if moved["n"] != 1 else ""}</b> '
                        f'to the new categories</p>', unsafe_allow_html=True)
            st.button("Undo", key="undo_move", type="tertiary", on_click=_undo_move)
        elif deleted:
            name = html.escape((deleted["description"] or deleted["category"]))
            st.markdown(f'<p class="undo-text">Deleted <b>{name}</b>, {money(deleted["amount"], None)}</p>', unsafe_allow_html=True)
            st.button("Undo", key="undo_delete", type="tertiary", on_click=_undo_delete)
        else:
            name = html.escape(edited["name"])
            st.markdown(f'<p class="undo-text">Saved changes to <b>{name}</b></p>', unsafe_allow_html=True)
            st.button("Undo", key="undo_edit", type="tertiary", on_click=_undo_edit)
        st.button("Dismiss", key="undo_dismiss", type="tertiary", icon=":material/close:", help="Dismiss",
                  on_click=lambda: [st.session_state.pop(k, None) for k in ("last_deleted", "last_edited", "last_moved")])


# ---------------------------------------------------------------- components

def _toggle_theme() -> None:
    st.session_state.theme = "dark" if theme_name() == "light" else "light"
    st.session_state.theme_picked = True        # from now on nav() keeps the cookie in step


def _theme_cookie() -> None:
    """Remember the theme you picked for a year, so a reload or a new tab opens in it."""
    if not st.session_state.get("theme_picked"):
        return
    secure = "; Secure" if str(getattr(st.context, "url", "") or "").startswith("https") else ""
    cookie = f"{THEME_COOKIE}={theme_name()}; Path=/; Max-Age=31536000; SameSite=Strict{secure}"
    with st.container(key="themecookie"):
        components.html(f"<script>parent.document.cookie = {json.dumps(cookie)};</script>", height=0)


def nav() -> None:
    """Thin translucent bar fixed to the top: wordmark, pages, add, appearance."""
    current = st.session_state.get("_page", "Overview")
    is_dark = theme_name() == "dark"
    with st.container(key="gnav", horizontal=True, vertical_alignment="center", gap=None):
        st.markdown(f'<div class="brand">{brand_mark(20)}<span>Ledger</span></div>', unsafe_allow_html=True, width="content")
        with st.container(key="gnav_links", horizontal=True, width="content", vertical_alignment="center", gap=None):
            for path, label, ic in NAV:
                key = f"nl_on_{label.lower()}" if label == current else f"nl_{label.lower()}"
                with st.container(key=key, width="content"):
                    st.page_link(path, label=label, icon=ic)
        with st.container(key="gnav_actions", horizontal=True, width="content", vertical_alignment="center", gap=None):
            # On Overview the opening section has its own Add button, so this one waits
            # until you scroll past it (see .before-hero in the CSS and the fx script).
            with st.container(key=f"navadd_{'overview' if current == 'Overview' else 'other'}", width="content"):
                if st.button("Add expense", key="nav_add", type="primary"):   # no help=: it only repeated the label
                    add_dialog()
            st.button(
                "Switch to light mode" if is_dark else "Switch to dark mode",
                # No help= tooltip: it opened at the far left of the page, and the label already names it.
                icon=":material/light_mode:" if is_dark else ":material/dark_mode:", key="nav_theme",
                on_click=_toggle_theme,
            )
            account_menu()
    _theme_cookie()


def account_menu() -> None:
    """The initial in a circle; opens to who is signed in and what they can do."""
    u = user()
    initial = (u["name"].strip()[:1] or u["email"][:1]).upper()
    with st.container(key="acct", width="content"), st.popover(initial, key="acct_menu", help="Your account"):
        st.markdown(
            f'<div class="acct-who"><span class="acct-avatar">{html.escape(initial)}</span>'
            f'<div><b>{html.escape(u["name"])}</b><span>{html.escape(u["email"])}</span></div></div>',
            unsafe_allow_html=True,
        )
        label = "Change password" if u["password_hash"] else "Set a password"
        if st.button(label, key="acct_password", type="tertiary"):
            password_dialog()
        # Built only when pressed (a callable, on its own thread), for this signed-in account only. The
        # byte-order mark lets Excel read names in any script; Ledger's own import skips it.
        st.download_button(
            "Download my expenses (CSV)", data=functools.partial(_export_bytes, u["id"]),
            file_name=f"ledger-expenses-{clock.today_date():%Y-%m-%d}.csv", mime="text/csv",
            key="acct_export", type="tertiary", on_click="ignore",
        )
        st.page_link("views/privacy.py", label="Privacy")
        st.button("Sign out", key="acct_sign_out", type="tertiary", on_click=auth.sign_out)
        if st.button("Delete account", key="acct_delete", type="tertiary"):
            delete_account_dialog()


def _export_bytes(user_id: int) -> bytes:
    return ("\ufeff" + db.export_csv(user_id)).encode("utf-8")


@st.dialog("Change password")
def password_dialog():
    u = user()
    with st.form("pw_form", border=False):
        current = st.text_input("Current password", type="password", autocomplete="current-password") if u["password_hash"] else ""
        new = st.text_input("New password", type="password", autocomplete="new-password",
                            help=f"At least {auth.MIN_PASSWORD} characters. A short phrase works well.")
        again = st.text_input("Confirm new password", type="password", autocomplete="new-password")
        if st.form_submit_button("Change password", type="primary", width="stretch"):
            if new != again:
                st.error("The new passwords don't match.")
                return
            try:
                auth.change_password(u, current, new, st.session_state.get("auth_token"))
            except auth.AuthError as e:
                st.error(str(e))
                return
            st.session_state.toast = "Password changed. Other devices were signed out."
            st.rerun()


@st.dialog("Delete your account?")
def delete_account_dialog():
    u = user()
    n = len(db.list_expenses(u["id"]))
    st.markdown(
        f'<p class="del-note" style="text-align:left">This permanently deletes your account and '
        f'{n} expense{"s" if n != 1 else ""}. It can\'t be undone.</p>',
        unsafe_allow_html=True,
    )
    with st.form("del_acct_form", border=False):
        if u["password_hash"]:
            proof = st.text_input("Enter your password to confirm", type="password", autocomplete="current-password")
        else:
            proof = st.text_input(f"Type {u['email']} to confirm")
        with st.container(key="del_actions"):
            confirmed = st.form_submit_button("Delete account", key="del_confirm", type="primary", width="stretch")
        if confirmed:
            try:
                ok = auth.check_own_password(u, proof) if u["password_hash"] else proof.strip().lower() == u["email"]
            except auth.AuthError as exc:
                st.error(f"{exc} Your account was not deleted.")
                return
            if not ok:
                st.error("That doesn't match. Your account was not deleted.")
                return
            db.delete_user(u["id"])
            auth.sign_out()
            st.rerun()


def csv_offer() -> None:
    """Once, for the first account on this machine: bring in the pre-accounts expenses.csv."""
    u = user()
    path = auth.legacy_csv()
    if not path or u["csv_offer_done"] or db.first_user_id() != u["id"]:
        return
    n = db.count_csv_rows(path)
    if not n:
        return
    with st.container(key="csv_offer", horizontal=True, vertical_alignment="center", gap="small"):
        st.markdown(f'<p class="undo-text">You have <b>{n} expense{"s" if n != 1 else ""}</b> saved from before accounts. '
                    f'Add them to your account?</p>', unsafe_allow_html=True)
        if st.button("Review", key="csv_import", type="tertiary"):
            import_dialog(str(path))
        st.button("Not now", key="csv_dismiss", type="tertiary", icon=":material/close:", help="Not now. Don't ask again.",
                  on_click=lambda: db.mark_csv_offer_done(u["id"]))


def _plain(text: str) -> str:
    """Text shown as a widget label exactly as typed: Streamlit reads labels as Markdown."""
    return "".join("\\" + ch if ch in "\\`*_{}[]()#+-.!|~<>$" else ch for ch in text)


def categories_offer() -> None:
    """Once, for accounts from before the newer categories: offer to move the expenses that look like
    they belong in one. Nothing moves until the person says which (categories_dialog)."""
    u = user()
    if u.get("categories_review_done", 1):
        return
    n = len(db.recategorize_candidates(u["id"]))
    if not n:
        return
    with st.container(key="cat_offer", horizontal=True, vertical_alignment="center", gap="small"):
        st.markdown(f'<p class="undo-text">Ledger now has categories like Groceries, Bills &amp; Utilities and Health. '
                    f'<b>{n} of your expenses</b> look like they belong in one.</p>', unsafe_allow_html=True)
        if st.button("Review", key="cat_review", type="tertiary"):
            categories_dialog()
        st.button("Not now", key="cat_dismiss", type="tertiary", icon=":material/close:", help="Not now. Don't ask again.",
                  on_click=lambda: db.set_categories_review_done(u["id"]))


@st.dialog("Move to the new categories", width="medium")
def categories_dialog():
    """Each expense that looks like it belongs in a newer category, ticked, under the one suggested.
    Untick any that are right where they are; nothing moves until Move."""
    u = user()
    found = db.recategorize_candidates(u["id"])
    st.markdown('<p class="imp-line">Untick any that are fine where they are. You can still change any '
                'expense afterwards.</p>', unsafe_allow_html=True)
    for cat in CATEGORIES:
        group = [r for r in found if r["to"] == cat]
        if not group:
            continue
        st.markdown(f'<div class="recat-head">{cat_icon(cat, 28)}<b>{html.escape(cat)}</b>'
                    f'<span>{len(group)} expense{"s" if len(group) != 1 else ""}</span></div>', unsafe_allow_html=True)
        for r in group:
            when = pd.Timestamp(r["date"])
            st.checkbox(_plain(f'{r["description"]}, {money(r["amount"], None)} on {when.day} {when:%b %Y}, '
                               f'now in {r["category"]}'), value=True, key=f'recat_{r["id"]}')
    moves = {r["id"]: r["to"] for r in found if st.session_state.get(f'recat_{r["id"]}', True)}
    n = len(moves)
    with st.container(horizontal=True, gap="small", key="recat_actions"):
        if st.button("Keep them where they are", key="recat_keep", width="stretch"):
            db.set_categories_review_done(u["id"])
            st.rerun()
        if st.button(f"Move {n} expense{'s' if n != 1 else ''}" if n else "Nothing ticked", key="recat_move",
                     type="primary", width="stretch", disabled=not n):
            old = {r["id"]: r["category"] for r in found if r["id"] in moves}
            moved = db.move_to_category(u["id"], moves)
            db.set_categories_review_done(u["id"])
            for k in ("last_deleted", "last_edited"):
                st.session_state.pop(k, None)
            st.session_state.last_moved = {"old": old, "n": moved}
            st.session_state.toast = f"Moved {moved} expense{'s' if moved != 1 else ''} to the new categories"
            st.rerun()


@st.dialog("Import your old expenses", width="medium")
def import_dialog(path: str):
    """Show exactly what an import will do before doing it: what's added, what's skipped and why."""
    u = user()
    rep = db.read_csv_import(u["id"], path)
    ready = len(rep.ready)
    lines = [f"<b>{ready} expense{'s' if ready != 1 else ''}</b> ready to import."]
    if rep.duplicates:
        lines.append(f"{rep.duplicates} {'was' if rep.duplicates == 1 else 'were'} imported before and will be left out.")
    if rep.guessed:
        lines.append(f"{rep.guessed} had a category Ledger doesn't use, so one was guessed from the description. "
                     "You can change any of them afterwards.")
    order = f"Dates are read as {rep.date_order}"
    if rep.date_order_assumed:
        order += ". None of the dates settle the order (like 05/06), so the Indian day-first order is used"
    lines.append(order + ".")
    st.markdown("".join(f'<p class="imp-line">{line}</p>' for line in lines), unsafe_allow_html=True)

    if rep.ready:
        sample = "".join(
            f'<tr><td>{pd.Timestamp(c["values"][3]):%d %b %Y}</td><td>{html.escape(c["values"][2] or "—")}</td>'
            f'<td>{html.escape(c["values"][1])}{" <span class=tag>guessed</span>" if c["guessed"] else ""}</td>'
            f'<td class="num">{money(c["values"][0] / 100, 2)}</td></tr>'
            for c in rep.ready[:5]
        )
        more = f'<p class="imp-more">and {ready - 5} more</p>' if ready > 5 else ""
        st.markdown(f'<table class="imp-table">{sample}</table>{more}', unsafe_allow_html=True)

    if rep.skipped:
        items = "".join(f"<li>Row {row}: {html.escape(reason)}</li>" for row, reason in rep.skipped[:8])
        extra = f"<li>and {len(rep.skipped) - 8} more</li>" if len(rep.skipped) > 8 else ""
        st.markdown(f'<p class="imp-line imp-warn">{len(rep.skipped)} row{"s" if len(rep.skipped) != 1 else ""} '
                    f'can\'t be imported:</p><ul class="imp-skip">{items}{extra}</ul>', unsafe_allow_html=True)

    with st.container(horizontal=True, gap="small", key="imp_actions"):
        if st.button("Not now", key="imp_cancel", width="stretch"):
            st.rerun()
        label = f"Import {ready} expense{'s' if ready != 1 else ''}" if ready else "Nothing to import"
        if st.button(label, key="imp_confirm", type="primary", width="stretch", disabled=not ready):
            result = db.import_csv(u["id"], path)
            db.mark_csv_offer_done(u["id"])
            msg = f"Imported {result.added} expense{'s' if result.added != 1 else ''}"
            if result.skipped:
                msg += f". Skipped {len(result.skipped)} that couldn't be read"
            st.session_state.toast = msg
            st.rerun()


# ---------------------------------------------------------------- components

def band(name: str, alt: bool = False):
    """A full-width section. Alternate bands are light grey, the rest match the page."""
    return st.container(key=f"band_{'alt' if alt else 'plain'}_{name}")


_FIGURE = re.compile(r"^(-?)₹([\d,]+)(\.\d+)?$")


def figure_html(text: str) -> str:
    """A money figure set like a printed price: the ₹ and the paise smaller than the rupees, so the
    rupees read first. The text stays one string (₹18,460.50) for copying and screen readers.
    Anything that isn't a plain amount is only escaped."""
    m = _FIGURE.match(text)
    if not m:
        return html.escape(text)
    sign, rupees, paise = m.groups()
    return (f'{sign}<span class="cur">₹</span>{rupees}'
            + (f'<span class="paise">{paise}</span>' if paise else ""))


def hero(title: str, sub: str = "", kicker: str = "", figure: str = "", label: str = "") -> None:
    """The page head. With a figure, the page's one total sits under the title, and the sentence under
    it says what it means."""
    kick = f'<p class="hero-kicker">{kicker}</p>' if kicker else ""
    sub_html = f'<p class="hero-sub">{sub}</p>' if sub else ""
    total = ""
    if figure:
        lab = f'<p class="total-label">{label}</p>' if label else ""
        total = f'<div class="total">{lab}<p class="total-fig">{figure_html(figure)}</p></div>'
    cls = "hero has-total" if figure else "hero"
    st.markdown(f'<div class="{cls}">{kick}<h1 class="hero-title">{title}</h1>{total}{sub_html}</div>',
                unsafe_allow_html=True)


def section(title: str, subtitle: str = "") -> None:
    sub = f'<p class="sec-sub">{subtitle}</p>' if subtitle else ""
    st.markdown(f'<div class="sec-head"><h2 class="sec-title">{title}</h2>{sub}</div>', unsafe_allow_html=True)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def not_ready(title: str, purpose: str, r: dict, df: pd.DataFrame, key: str) -> None:
    """Forecast and Insights before there's enough to go on (see readiness): what it takes, how far
    along you are, and that there's no need to wait, since what you spent before you started counts."""
    from ledger.domain.forecast import MIN_ACTIVE_DAYS, MIN_LOGGING_DAYS
    today = clock.today()
    if not r["expenses"]:
        sub = f"It takes two weeks of your spending to {purpose}. Add what you've spent lately, and it can start now."
    elif r["days_to_go"] == 0:
        sub = "Add what you've spent today, and it's ready."
    else:
        on = today + pd.Timedelta(days=r["days_to_go"])
        sub = (f"Keep logging and it's ready on <b>{on:%a} {on.day} {on:%b}</b>. "
               "Or add what you spent before you started, and it can be ready now.")
    with band("hero_compact"):
        hero(title, sub)
        if r["expenses"]:
            frac = min(r["span"] / MIN_LOGGING_DAYS, r["active"] / MIN_ACTIVE_DAYS, 1.0)
            seen = df[df["date"].dt.normalize() <= today]
            by_cat = seen.groupby("category")["amount"].sum().sort_values(ascending=False)
            share = by_cat.iloc[0] / by_cat.sum() if by_cat.sum() else 0
            where = (f"all of it on {html.escape(by_cat.index[0])}" if len(by_cat) == 1 else
                     f"{'mostly' if share >= 0.5 else 'the most'} on {html.escape(by_cat.index[0])}")
            st.markdown(
                f'<div class="learn"><div class="learn-bar"><i style="--f:{frac:.3f}"></i></div>'
                f'<p class="md-hint">It takes two weeks of spending, with expenses on at least {MIN_ACTIVE_DAYS} different days. '
                f'So far: {_plural(r["active"], "day")} with expenses since {clock.short_date(r["first"], today)}, '
                f'{money(by_cat.sum(), None)} in all, {where}.</p></div>', unsafe_allow_html=True)
        with st.container(horizontal=True, gap="small", key=f"{key}_actions"):
            if st.button("Add past expenses", type="primary", key=f"{key}_past"):
                add_past()
            if st.button("Add expense", key=f"{key}_add"):
                add_dialog()


def basis(b: dict | None, lead: str = "Based on") -> None:
    """One quiet line saying what a page's figures come from, so numbers built on expenses you added
    from before you started are visibly built on them."""
    if not b or not b.get("expenses") or b.get("since") is None:
        return
    st.markdown(f'<p class="basis">{lead} {_plural(b["expenses"], "expense")} since '
                f'{clock.short_date(b["since"], clock.today())}.</p>', unsafe_allow_html=True)


def empty(title: str, body: str) -> None:
    st.markdown(f'<div class="empty"><h3>{title}</h3><p class="muted">{body}</p></div>', unsafe_allow_html=True)


def stat_tile(label: str, value: str, foot: str = "", color: str | None = None, span: int = 3) -> str:
    """One figure in a row of them."""
    dot = f'<span class="dot" style="background:{color}"></span>' if color else ""
    word = " word" if not any(ch.isdigit() for ch in value) else ""
    foot_html = f'<div class="tile-foot">{foot}</div>' if foot else ""
    return (
        f'<div class="tile s{span}"><div class="tile-label">{dot}{html.escape(label)}</div>'
        f'<div class="tile-value{word}" style="--n:{len(value)}">{figure_html(value)}</div>{foot_html}</div>'
    )


def bento(tiles: list[str], cls: str = "") -> None:
    st.markdown(f'<div class="bento {cls}">{"".join(tiles)}</div>', unsafe_allow_html=True)


def verb(pointer: str, touch: str) -> str:
    """'Click' for a mouse, 'Tap' on a touch screen: both are in the page, CSS shows the right one."""
    return f'<span class="v-ptr">{pointer}</span><span class="v-tch">{touch}</span>'


def change_phrase(pct: float | None, against: str) -> str:
    """'12% less than <against>' / 'about the same as …' / '' when there's nothing to compare."""
    if pct is None or pd.isna(pct):
        return ""
    if abs(pct) < 1:
        return f"about the same as {against}"
    return f"{abs(pct):.0f}% {'more' if pct > 0 else 'less'} than {against}"


def ordinal(n: int) -> str:
    """1st, 2nd, 3rd, 4th, 11th, 12th, 13th, 21st…"""
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def share(part: float, whole: float) -> str:
    """A percentage that never says 0% for something that exists, or 100% when something else does."""
    if not whole:
        return "0%"
    x = part / whole * 100
    if 0 < x < 0.5:
        return "<1%"
    if 99.5 <= x < 100:
        return ">99%"
    return f"{x:.0f}%"


REST = "Everything else"
TOP_N = 5


def top_categories(totals: pd.Series, n: int = TOP_N) -> pd.Series:
    """The n biggest categories, then everything else together (Other included), so a chart never has
    more colours than can be told apart. With n + 1 or fewer, every category keeps its own."""
    totals = totals[totals > 0].sort_values(ascending=False)
    if len(totals) <= n + 1:
        return totals
    head = totals.drop("Other", errors="ignore").iloc[:n]
    return pd.concat([head, pd.Series({REST: float(totals.drop(head.index).sum())})])


def category_strip(totals: pd.Series) -> str:
    totals = top_categories(totals)
    total = totals.sum() or 1
    bars = "".join(
        f'<span style="--c:{cat_color(k)};width:{v / total * 100:.2f}%"></span>'
        for i, (k, v) in enumerate(totals.items())
    )
    legend = "".join(
        f'<span><span class="dot" style="background:{cat_color(k)}"></span>{html.escape(k)}<b>{share(v, total)}</b></span>'
        for k, v in totals.items()
    )
    return f'<div class="strip">{bars}</div><div class="legend">{legend}</div>'


def cat_line(cat: str, amt: float, total: float, peak: float, note: tuple | None = None,
             cls: str = "", chevron: bool = False) -> str:
    """One category on a grid: icon | name and share | amount (| chevron), and below the name its bar,
    below the amount its note. Every line in a list has the same columns, so bars, shares and amounts
    line up whatever the notes say. `cls` adds "noted" or "noted-short" (room for a note) or "dim"."""
    note_html = f'<div class="meter-note {note[1]}">{note[0]}</div>' if note else '<div class="meter-note"></div>'
    chev = f'<span class="row-chev">{icon("chevron", 16, 2.2)}</span>' if chevron else ""
    return (
        f'<div class="meter-row cat-line{" chev" if chevron else ""} {cls}">{cat_icon(cat, 36)}'
        f'<div class="meter-name">{html.escape(cat)}</div><span class="meter-share">{share(amt, total)}</span>'
        f'<div class="meter-amt">{money(amt, None)}</div>'
        f'<div class="meter"><i style="--c:{cat_color(cat)};width:{amt / (peak or 1) * 100:.1f}%"></i></div>'
        f'{note_html}{chev}</div>'
    )


def meters(totals: pd.Series, notes: dict | None = None, focus: str | None = None) -> str:
    """A bar per category. `notes` adds a small line under an amount (like a change);
    with `focus`, the other categories fade."""
    total, peak, notes = totals.sum() or 1, totals.max() or 1, notes or {}
    room = "noted-short" if notes else ""
    return "".join(cat_line(cat, amt, total, peak, notes.get(cat), f'{room}{" dim" if focus and cat != focus else ""}')
                   for cat, amt in totals.items())


def meter_row(cat: str, amt: float, total: float, peak: float, note: tuple | None = None, state: str = "",
              noted: bool = False, entries: pd.DataFrame | None = None) -> str:
    """A month's category, which opens in place into its expenses. `state` is "", "open" or "dim".
    The expenses are always in the page, folded away, so opening and closing can start the moment
    it's clicked (the fx script), not after the server answers."""
    inner = day_entries(entries) if entries is not None and len(entries) else ""
    return (f'<div class="md-cat {state}">{cat_line(cat, amt, total, peak, note, "noted" if noted else "", True)}'
            f'<div class="de-wrap">{inner}</div></div>')


def day_entries(rows: pd.DataFrame) -> str:
    """A category's expenses in a month, by date: the content a category row opens into."""
    parts = []
    for day, group in rows.sort_values(["date", "amount"], ascending=[False, False]).groupby(rows["date"].dt.normalize(), sort=False):
        items = "".join(
            f'<div class="de-item"><span>{html.escape(r["description"] or r["category"])}</span>'
            f'<span class="de-pay">{html.escape(str(r["payment_method"]))}</span><b>{money(r["amount"], None)}</b></div>'
            for _, r in group.iterrows())
        parts.append(f'<div class="de-day"><div class="de-date"><b>{day.day}</b><span>{day:%a}</span></div>'
                     f'<div class="de-items">{items}</div></div>')
    return f'<div class="de">{"".join(parts)}</div>'


def pay_style(method: str) -> dict:
    return PAYMENT_STYLE.get(method, {"light": "#8e8e93", "dark": "#98989d", "icon": "dots"})


def sparkline(values: list[float], color: str, w: int = 120, h: int = 36) -> str:
    """A tiny trend line with a soft fill; the last point is marked."""
    if len(values) < 2 or max(values) <= 0:
        return ""
    top = max(values)
    pts = [(i * w / (len(values) - 1), h - 4 - (v / top) * (h - 10)) for i, v in enumerate(values)]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area = f"0,{h} {line} {w},{h}"
    lx, ly = pts[-1]
    return (f'<svg class="spark" viewBox="0 0 {w} {h}" width="{w}" height="{h}" preserveAspectRatio="none" aria-hidden="true">'
            f'<polygon points="{area}" fill="{color}" opacity=".14"/>'
            f'<polyline points="{line}" fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="3" fill="{color}"/></svg>')


def pay_cards(view: pd.DataFrame, months: pd.PeriodIndex) -> str:
    """How you pay, as a set of cards: share, total, how often, a typical payment and the trend. With
    three ways to pay, the main one takes two of the four columns; with four, each takes one, so none
    is left alone on a second row."""
    total = view["amount"].sum() or 1
    by = view.groupby("payment_method")["amount"].agg(["sum", "count", "median"]).sort_values("sum", ascending=False)
    recent = months[-6:]
    cards = []
    for i, (method, r) in enumerate(by.iterrows()):
        st_ = pay_style(method)
        c = st_[theme_name()]
        rows = view[view["payment_method"] == method]
        trend = rows.groupby(rows["date"].dt.to_period("M"))["amount"].sum().reindex(recent, fill_value=0.0).tolist()
        spark = sparkline(trend, tokens()["ink2"]) if len(recent) > 1 else ""
        frac = r["sum"] / total
        cards.append(
            f'<div class="pay-card{" lead" if i == 0 and len(by) == 3 else ""}" style="--c:{c};--f:{frac:.3f};--k:{i}">'
            f'<div class="pc-top"><span class="pc-icon">{icon(st_["icon"], 20, 1.9)}</span>'
            f'<span class="pc-name">{html.escape(str(method))}</span><span class="pc-share">{share(r["sum"], total)}</span></div>'
            f'<div class="pc-amt">{money(r["sum"], None)}</div>'
            f'<div class="pc-bar"><i></i></div>'
            f'<div class="pc-foot"><span>{int(r["count"])} payment{"s" if r["count"] != 1 else ""}<br>'
            f'usually {money(r["median"])}</span>{spark}</div></div>'
        )
    return f'<div class="pay-grid">{"".join(cards)}</div>'


def day_label(day) -> str:
    today = clock.today()
    if pd.isna(day):
        return "Undated"
    if day == today:
        return "Today"
    if day == today - pd.Timedelta(days=1):
        return "Yesterday"
    return day.strftime("%A, %d %B %Y" if day.year != today.year else "%A, %d %B")


def tx_row_html(r) -> str:
    title = html.escape(r["description"] or r["category"])
    when = f"{r['date']:%d %b %Y}" if not pd.isna(r["date"]) else ""
    return (
        f'<div class="tx">{cat_icon(r["category"], 40)}'
        f'<div class="tx-main"><div class="tx-title">{title}</div>'
        f'<div class="tx-meta"><span class="tx-cat">{html.escape(r["category"])}</span><span class="tag">{html.escape(str(r["payment_method"]))}</span>'
        f'<span class="tx-when">{when}</span></div></div>'
        f'<div class="tx-amt">{money(r["amount"], None)}</div></div>'
    )


def transaction_list(df: pd.DataFrame) -> str:
    """Read-only list as one block of HTML."""
    if df.empty:
        return (f'<div class="empty"><h3>Nothing logged yet</h3><p class="muted">{verb("Click", "Tap")} Add expense '
                'above to record your first one.</p></div>')
    parts = ['<div class="tx-list">']
    for day, group in df.sort_values(["date", "id"], ascending=False).groupby(df["date"].dt.normalize(), sort=False):
        parts.append(f'<div class="tx-group">{day_label(day)}</div>')
        parts.extend(tx_row_html(r) for _, r in group.iterrows())
    parts.append("</div>")
    return "".join(parts)


def expense_list(df: pd.DataFrame, limit: int | None = None) -> None:
    """The list. Clicking or tapping a row opens Edit (the fx script presses the row's Edit button),
    and Delete is inside Edit. The row's own Edit and Delete buttons stay for keyboards and screen
    readers, faint on screens with a mouse and hidden from sight on touch screens."""
    if pending := st.session_state.pop("pending_delete", None):
        confirm_delete(pending)
    df = df.sort_values(["date", "id"], ascending=False)
    if limit is not None:
        df = df.head(limit)         # each row is a few widgets: thousands at once would crawl
    with st.container(key="txlist", gap=None):
        for day, group in df.groupby(df["date"].dt.normalize(), sort=False):
            st.markdown(f'<div class="tx-group">{day_label(day)}</div>', unsafe_allow_html=True)
            for _, r in group.iterrows():
                row = r.to_dict()
                name = plain(row["description"] or row["category"])
                with st.container(key=f"txrow_{int(row['id'])}", horizontal=True, vertical_alignment="center", gap=None):
                    st.markdown(tx_row_html(row), unsafe_allow_html=True)
                    if st.button(f"Edit {name}", key=f"txedit_{int(row['id'])}", icon=":material/edit:", type="tertiary",
                                 help=f"Edit {name}"):
                        edit_dialog(row)
                    if st.button(f"Delete {name}", key=f"txdel_{int(row['id'])}", icon=":material/delete:", type="tertiary",
                                 help=f"Delete {name}"):
                        confirm_delete(row)


def insight_tile(icon_name: str, color: str, title: str, body: str, span: int = 6) -> str:
    return (
        f'<div class="tile s{span}"><span class="cat-icon" style="--c:{color};width:44px;height:44px">{icon(icon_name, 22, 2)}</span>'
        f'<div class="tile-title">{title}</div><div class="tile-body">{body}</div></div>'
    )


def ring(fraction: float, color: str, size: int = 150, stroke: int = 14) -> str:
    fraction = max(0.0, min(1.0, fraction))
    r = (size - stroke) / 2
    circ = 2 * math.pi * r
    return (
        f'<svg class="ring" width="{size}" height="{size}" viewBox="0 0 {size} {size}" style="transform:rotate(-90deg)">'
        f'<circle cx="{size/2}" cy="{size/2}" r="{r}" fill="none" stroke="color-mix(in srgb, var(--ink) 8%, transparent)" stroke-width="{stroke}"/>'
        f'<circle class="arc" cx="{size/2}" cy="{size/2}" r="{r}" fill="none" stroke="{color}" stroke-width="{stroke}" '
        f'stroke-linecap="round" stroke-dasharray="{circ:.1f}" stroke-dashoffset="{circ * (1 - fraction):.1f}" '
        f'style="--circ:{circ:.1f};--off:{circ * (1 - fraction):.1f}"/></svg>'
    )


def greeting() -> str:
    """Time-of-day greeting with the user's first name (escaped: it is user input)."""
    h = clock.now().hour
    base = "Good morning" if h < 12 else "Good afternoon" if h < 17 else "Good evening"
    first = (st.session_state.get("_user") or {}).get("name", "").split()
    return f"{base}, {html.escape(first[0])}" if first else base


# -------------------------------------------------------------------- charts

def style_fig(fig: go.Figure, height: int = 340) -> go.Figure:
    t = tokens()
    fig.update_layout(
        height=height,
        margin=dict(l=4, r=4, t=10, b=4),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Helvetica Neue', sans-serif", color=t["ink2"], size=12),
        hoverlabel=dict(
            bgcolor=t["hover_bg"], bordercolor=t["hover_bg"], align="left",
            font=dict(color=t["tip_ink"], size=13, family="-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Helvetica Neue', sans-serif"),
        ),
        dragmode=False,
        showlegend=False,
        transition=dict(duration=500, easing="cubic-in-out"),
    )
    fig.update_xaxes(showgrid=False, zeroline=False, linecolor=t["hair"], tickfont=dict(color=t["ink2"]))
    fig.update_yaxes(gridcolor=t["grid"], zeroline=False, showline=False, tickprefix="₹", tickfont=dict(color=t["ink3"]))
    return fig


def chart(fig: go.Figure, key: str | None = None) -> None:
    st.plotly_chart(
        fig, width="stretch", key=key,
        config={"displayModeBar": False, "scrollZoom": False, "doubleClick": False, "showTips": False, "showAxisDragHandles": False},
    )


def tip(main: str, sub: str) -> str:
    """Hover template: a bold figure over a quieter line of context."""
    return f"<b>{main}</b><br><span style='color:{tokens()['tip_sub']}'>{sub}</span><extra></extra>"


def monthly_totals(df: pd.DataFrame, logged: pd.DataFrame | None = None) -> pd.Series:
    """Total per month from the first to the last month in `df`.

    A month with no expenses at all (in `logged`, by default `df`) is NaN: a gap in
    logging, not a month of zero spending, so charts leave a gap instead of dipping
    to ₹0. A month that was logged but has nothing in `df` (say, a filtered-out
    category) is a real 0.
    """
    if df.empty:
        return pd.Series(dtype=float)
    dated = df.dropna(subset=["date"])
    s = dated.groupby(dated["date"].dt.to_period("M"))["amount"].sum().sort_index()
    if s.empty:
        return s
    base = dated if logged is None else logged.dropna(subset=["date"])
    logged_months = set(base["date"].dt.to_period("M"))
    full = s.reindex(pd.period_range(s.index.min(), s.index.max(), freq="M"))
    return full.where(full.notna() | ~full.index.isin(list(logged_months)), 0.0)


def area_chart(months: pd.Series, forecast: float | None = None, height: int = 320,
               projection: float | None = None) -> go.Figure:
    """Monthly totals. With `forecast`, a dotted line runs to next month; with `projection`,
    it starts from the current month's projected total instead of its partial one."""
    t = tokens()
    accent = t["accent"]
    x = [p.to_timestamp() for p in months.index]
    indian = indian_grouping()
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=x, y=months.values, mode="lines+markers", line=dict(color=accent, width=3, shape="linear"),
        marker=dict(size=7, color=t["tile"], line=dict(color=accent, width=2.5)),
        fill="tozeroy", fillcolor=_alpha(accent, 0.10), connectgaps=False,
        customdata=[money(v, None, indian=indian) if pd.notna(v) else "" for v in months.values],
        hovertemplate=tip("%{customdata}", "%{x|%B %Y}"), name="Actual",
    ))
    peaks = [months.max(skipna=True)]
    if forecast is not None and len(x):
        nxt = (months.index[-1] + 1).to_timestamp()
        start = projection if projection is not None else months.values[-1]
        fig.add_trace(go.Scatter(
            x=[x[-1], nxt], y=[start, forecast], mode="lines+markers",
            line=dict(color=accent, width=3, dash="dot"),
            marker=dict(size=[11 if projection is not None else 0, 13], color=[t["tile"], accent],
                        line=dict(color=accent, width=2.5)),
            customdata=[[money(start, indian=indian), "projected"], [money(forecast, indian=indian), "forecast"]],
            hovertemplate=tip("%{customdata[0]}", "%{x|%B %Y}, %{customdata[1]}"), name="Forecast",
        ))
        fig.add_vrect(x0=x[-1], x1=nxt, fillcolor=_alpha(accent, 0.05), line_width=0)
        peaks += [start, forecast]
    fig = style_fig(fig, height)
    money_axis(fig, "y", max(float(p) for p in peaks if p is not None and pd.notna(p)) if peaks else 0)
    fig.update_xaxes(tickformat="%b %y", dtick="M1" if len(x) <= 14 else "M2",
                     showspikes=True, spikemode="across", spikesnap="data", spikethickness=1,
                     spikedash="solid", spikecolor=t["hair"])
    fig.update_layout(hoverdistance=40, spikedistance=-1)
    return fig


def donut(totals: pd.Series, height: int = 320) -> go.Figure:
    t = tokens()
    fig = go.Figure(go.Pie(
        labels=totals.index, values=totals.values, hole=0.74, sort=False, direction="clockwise",
        marker=dict(colors=[cat_color(c) for c in totals.index], line=dict(color=t["tile"], width=3)),
        textinfo="none", customdata=[money(v, None) for v in totals.values],
        hovertemplate=tip("%{customdata}", "%{label}, %{percent} of the total"),
    ))
    fig.add_annotation(text=f"<b>{money(totals.sum(), None)}</b>", showarrow=False, y=0.54, font=dict(size=24, color=t["ink"]))
    fig.add_annotation(text="in total", showarrow=False, y=0.42, font=dict(size=13, color=t["ink2"]))
    return style_fig(fig, height)


def month_bars(view: pd.DataFrame, months: pd.PeriodIndex, logged: set, one_off: pd.Series,
               selected: pd.Period | None = None, height: int = 360) -> tuple[go.Figure, list]:
    """One bar per month, stacked by category, for clicking into a month.

    One-off purchases (one_off is True) sit on top as hatched segments so regular spending stays
    readable. Months with nothing logged get a faint marker instead of a bar. Returns the figure
    and, per trace, the category it shows (None for the gap markers), to map clicks back.
    """
    t = tokens()
    indian = indian_grouping()
    x = [p.to_timestamp() for p in months]
    labels = [p.strftime("%B %Y") for p in months]
    sel = [i for i, p in enumerate(months) if p == selected]
    regular, extra = view[~one_off.reindex(view.index, fill_value=False)], view[one_off.reindex(view.index, fill_value=False)]
    by_month = view.groupby(view["date"].dt.to_period("M"))["amount"].sum().reindex(months, fill_value=0.0)
    # The biggest few categories over the whole view keep their colour; the rest share one grey
    # segment, which opens the month without focusing on any one category.
    shown = top_categories(regular.groupby("category")["amount"].sum())
    cats = [c for c in shown.index if c != REST]
    rest = [c for c in regular.groupby("category")["amount"].sum().sort_values(ascending=False).index if c not in cats]
    fig, trace_cats = go.Figure(), []
    style = dict(selectedpoints=sel if selected is not None else None,
                 selected=dict(marker=dict(opacity=1)), unselected=dict(marker=dict(opacity=0.22)))

    for cat in cats + ([REST] if REST in shown.index else []):
        rows = regular[regular["category"].isin(rest)] if cat == REST else regular[regular["category"] == cat]
        name = f"{REST} ({', '.join(rest[:3])}{', and more' if len(rest) > 3 else ''})" if cat == REST else cat
        y = rows.groupby(rows["date"].dt.to_period("M"))["amount"].sum().reindex(months, fill_value=0.0)
        fig.add_trace(go.Bar(
            x=x, y=y.values, name=cat, meta=None if cat == REST else cat, marker=dict(color=cat_color(cat), line=dict(width=0)),
            customdata=[[money(v, None, indian=indian), lab, share(v, by_month.iloc[i])] for i, (v, lab) in enumerate(zip(y.values, labels))],
            hovertemplate=tip("%{customdata[0]}", f"{html.escape(name)}, %{{customdata[1]}} (%{{customdata[2]}} of the month)"),
            **style,
        ))
        trace_cats.append(None if cat == REST else cat)

    for _, r in extra.sort_values("date").iterrows():
        p = r["date"].to_period("M")
        name = (r["description"] or r["category"]).strip()
        fig.add_trace(go.Bar(
            x=[p.to_timestamp()], y=[r["amount"]], name=name, meta=r["category"],   # meta: the row it opens
            marker=dict(color=_alpha(cat_color(r["category"]), 0.35), line=dict(color=cat_color(r["category"]), width=1.5),
                        pattern=dict(shape="/", fgcolor=cat_color(r["category"]), size=7, solidity=0.25)),
            customdata=[[money(r["amount"], None, indian=indian), p.strftime("%B %Y")]],
            hovertemplate=tip("%{customdata[0]}", f"{html.escape(name)}, a one-off in %{{customdata[1]}}"),
            selectedpoints=([0] if p == selected else []) if selected is not None else None,
            selected=style["selected"], unselected=style["unselected"],
        ))
        trace_cats.append(r["category"])

    gaps = [i for i, p in enumerate(months) if p not in logged]
    for i in gaps:                     # a quiet dash you can hover, not a bar you can click
        fig.add_annotation(x=x[i], y=0, yshift=6, text="—", showarrow=False, font=dict(size=16, color=t["ink3"]),
                           hovertext=f"Nothing logged in {labels[i]}", hoverlabel=dict(bgcolor=t["hover_bg"], font=dict(color=t["tip_ink"])))

    # Scale to regular spending. A one-off that would squash every other month runs off the top
    # instead, with its total written where it leaves the chart.
    reg_by_month = regular.groupby(regular["date"].dt.to_period("M"))["amount"].sum().reindex(months, fill_value=0.0)
    top = float(by_month.max()) if len(by_month) else 0.0
    capped = len(extra) > 0 and top > 1.8 * float(reg_by_month.max() or 0) > 0
    if capped:
        top = float(reg_by_month.max()) * 1.3
    fig = style_fig(fig, height)
    money_axis(fig, "y", top * 1.12)
    ceiling = fig.layout.yaxis.range[1] if fig.layout.yaxis.range else top

    # The month's total above each bar, so nobody has to read it off the axis.
    for i, (when, total) in enumerate(zip(x, by_month.values)):
        if total <= 0:
            continue
        lit = t["ink"] if (selected is None or i in sel) else t["ink3"]
        if total > ceiling:
            names = extra[extra["date"].dt.to_period("M") == months[i]]
            name = (names.iloc[0]["description"] or names.iloc[0]["category"]) if len(names) else ""
            fig.add_annotation(x=when, y=ceiling, yshift=-14, showarrow=False, bgcolor=t["tile"], borderpad=3,
                               text=f"<b>{short_money(total, indian=indian)}</b> ↑" + (f"<br>incl. {html.escape(name)}" if name else ""),
                               font=dict(size=11, color=lit))
        else:
            fig.add_annotation(x=when, y=total, text=short_money(total, indian=indian), showarrow=False, yshift=12,
                               font=dict(size=12, color=lit))

    fig.update_layout(barmode="stack", bargap=0.38 if len(months) > 3 else 0.55, barcornerradius=7,
                      clickmode="event+select", hovermode="closest", margin=dict(l=4, r=4, t=26, b=4))
    fig.update_xaxes(tickformat="%b" if months[0].year == months[-1].year else "%b %y", dtick="M1" if len(months) <= 14 else "M2",
                     tickfont=dict(size=13, color=t["ink2"]), fixedrange=True)
    fig.update_yaxes(fixedrange=True)
    return fig, trace_cats


def outlook_chart(o: dict, height: int = 380) -> go.Figure:
    """This month's running total against your usual range for each day, and where it's heading.

    The band is the middle half of your recent months (25th to 75th percentile), the dashed line
    their median. From today, a cone shows the likely range for the rest of the month (2.4, 2.9).
    """
    t = tokens()
    indian = indian_grouping()
    month, dim, day = o["month"], o["days_in_month"], o["day"]
    dates = [month.start_time + pd.Timedelta(days=i) for i in range(dim)]
    label = [f"{d.day} {d:%b}" for d in dates]
    accent = t["accent"]
    fig = go.Figure()
    top = max(o["curve"] or [0])
    if o["stage"] == "usual":
        low, mid, high = zip(*o["band"])
        fig.add_trace(go.Scatter(x=dates, y=high, mode="lines", line=dict(width=0), hoverinfo="skip", showlegend=False))
        fig.add_trace(go.Scatter(x=dates, y=low, mode="lines", line=dict(width=0), fill="tonexty",
                                 fillcolor=_alpha(t["ink3"], 0.16), hoverinfo="skip"))
        fig.add_trace(go.Scatter(
            x=dates, y=mid, mode="lines", line=dict(color=t["ink3"], width=1.5, dash="dash"), name="Usual",
            customdata=[[label[i], money(mid[i], indian=indian), money(low[i], indian=indian), money(high[i], indian=indian)] for i in range(dim)],
            hovertemplate=tip("Usual by %{customdata[0]}: %{customdata[1]}", "Most months: %{customdata[2]} to %{customdata[3]}"),
        ))
        top = max(top, max(high))
    end = o.get("end")
    if end and o["days_left"] > 0:
        now = o["curve"][-1] if o["curve"] else 0.0
        extra = o["spent"] - o["spent_regular"]                          # one-offs sit outside the curve
        x2 = [dates[day - 1], dates[-1]]
        fig.add_trace(go.Scatter(x=x2, y=[now, end["high"] - extra], mode="lines", line=dict(width=0), hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=x2, y=[now, end["low"] - extra], mode="lines", line=dict(width=0), fill="tonexty",
                                 fillcolor=_alpha(accent, 0.14), hoverinfo="skip"))
        fig.add_trace(go.Scatter(
            x=x2, y=[now, end["mid"] - extra], mode="lines+markers", line=dict(color=accent, width=2.5, dash="dot"),
            marker=dict(size=[0, 11], color=[accent, t["tile"]], line=dict(color=accent, width=2.5)), name="Likely",
            customdata=[["", ""], [money(end["mid"] - extra, indian=indian),
                                   f"likely by {label[-1]} ({money(end['low'] - extra, indian=indian)} to {money(end['high'] - extra, indian=indian)})"]],
            hovertemplate=tip("%{customdata[0]}", "%{customdata[1]}"),
        ))
        top = max(top, end["high"] - extra)
    fig.add_trace(go.Scatter(
        x=dates[:day], y=o["curve"], mode="lines", line=dict(color=accent, width=3.5, shape="spline", smoothing=0.4),
        name="This month", customdata=[[label[i], money(v, None, indian=indian)] for i, v in enumerate(o["curve"])],
        hovertemplate=tip("%{customdata[1]}", "Spent by %{customdata[0]}"),
    ))
    if o["curve"]:
        fig.add_trace(go.Scatter(x=[dates[day - 1]], y=[o["curve"][-1]], mode="markers", hoverinfo="skip",
                                 marker=dict(size=12, color=accent, line=dict(color=t["tile"], width=3))))
        # Centred, the label hangs off the plot near either edge; there it sits on the inner side.
        side = "right" if day > dim - 3 else "left" if day < 4 else "center"
        fig.add_annotation(x=dates[day - 1], y=o["curve"][-1], text="<b>Today</b>", showarrow=False, yshift=20,
                           xanchor=side, xshift={"right": 6, "left": -6, "center": 0}[side],
                           font=dict(size=12, color=t["ink"]))
    fig = style_fig(fig, height)
    money_axis(fig, "y", top * 1.1)
    ticks = [d for d in dates if d.day in (1, 8, 15, 22) or d.day == dim]
    fig.update_xaxes(tickvals=ticks, ticktext=[f"{d.day} {d:%b}" for d in ticks], range=[dates[0] - pd.Timedelta(hours=12), dates[-1] + pd.Timedelta(hours=12)],
                     fixedrange=True, showspikes=True, spikemode="across", spikesnap="cursor", spikethickness=1,
                     spikedash="solid", spikecolor=t["hair"])
    fig.update_yaxes(fixedrange=True)
    fig.update_layout(hovermode="closest", hoverdistance=30, spikedistance=-1)
    return fig


def compare_rows(items: list[dict], end_day: str | None = None) -> str:
    """Per category: this month so far as a bar, with a tick where a usual month is by now.
    With `end_day` ("31 Dec"), each row also says where the category is likely to finish."""
    peak = max([max(i["now"], i["usual"]) for i in items] + [1])
    rows = []
    for i in items:
        gap = i["gap"]
        if not i["usual"]:
            note, cls = "new this month", ""
        elif abs(gap) < max(0.08 * i["usual"], 50):
            note, cls = "about usual", ""
        else:
            note, cls = f"{money(abs(gap))} {'more' if gap > 0 else 'less'} than usual", "up" if gap > 0 else "down"
        likely = ""
        if end_day and "end" in i:
            likely = f'<div class="meter-note likely">likely {money(i["end"]["mid"])} by {end_day}</div>'
        rows.append(
            f'<div class="cmp-row">{cat_icon(i["category"], 36)}'
            f'<div><div class="meter-name">{html.escape(i["category"])}<span class="meter-note {cls}">{note}</span></div>'
            f'<div class="meter cmp"><i style="--c:{cat_color(i["category"])};width:{i["now"] / peak * 100:.1f}%"></i>'
            f'<b style="left:{i["usual"] / peak * 100:.1f}%" title="Usual by now: {money(i["usual"])}"></b></div></div>'
            f'<div class="meter-amt">{money(i["now"], None)}<div class="meter-note">{"no usual yet" if not i["usual"] else "usual " + money(i["usual"])}</div>{likely}</div></div>'
        )
    return "".join(rows)


def category_forecast(items: list[dict]) -> str:
    """Next month per category: a likely amount, and the range most recent months fell in."""
    cells = []
    for i in items:
        n = i["next"]
        rng = (f"{money(n['low'])} to {money(n['high'])}" if round(n["low"], -1) != round(n["high"], -1)
               else "the same most months")
        cells.append(
            f'<div class="nc-item">{cat_icon(i["category"], 32)}<div><div class="nc-name">{html.escape(i["category"])}</div>'
            f'<div class="nc-amt">{money(n["mid"])}</div><div class="nc-rng">{rng}</div></div></div>')
    return f'<div class="nc-grid">{"".join(cells)}</div>'


def month_calendar(df: pd.DataFrame, month: pd.Period, color: str) -> str:
    """The month as a calendar: each day tinted by how much was spent, Monday first."""
    days = df.groupby(df["date"].dt.day)["amount"].agg(["sum", "count"])
    peak = float(days["sum"].max()) if len(days) else 0
    today = clock.today()
    first = month.start_time
    t = tokens()
    empty = _mix(_rgb(t["alt"]), _rgb(t["ink"]), 0.05)      # a day's cell before any colour, as the CSS draws it
    cells = [f'<span class="cal-h">{d}</span>' for d in "MTWTFSS"]
    cells += ['<span class="cal-pad"></span>'] * first.weekday()
    for day in range(1, month.days_in_month + 1):
        when = first + pd.Timedelta(days=day - 1)
        spent, count = (float(days.at[day, "sum"]), int(days.at[day, "count"])) if day in days.index else (0.0, 0)
        level = (spent / peak) ** 0.5 if peak and spent else 0      # square root: small days still show
        future = when > today
        title = (f"{day} {when:%b}: {money(spent, None)}, {count} expense{'s' if count != 1 else ''}" if spent
                 else f"{day} {when:%b}: {'still to come' if future else 'nothing spent'}")
        cls = "cal-d" + (" cal-spent" if spent else "") + (" cal-future" if future else "") + (" cal-top" if spent and spent == peak else "")
        # The number in whichever ink reads best on this day's own shade (the CSS mixes the same way).
        ink = f";color:{_ink_on(_mix(empty, _rgb(color), level * 0.85))}" if spent else ""
        cells.append(f'<span class="{cls}" style="--lv:{level:.2f};--c:{color};--i:{day}{ink}" title="{html.escape(title)}" '
                     f'aria-label="{html.escape(title)}">{day}</span>')
    return f'<div class="cal">{"".join(cells)}</div>'


def _rgb(hex_color: str) -> tuple[float, float, float]:
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _mix(a: tuple, b: tuple, share_b: float) -> tuple:
    return tuple(x + (y - x) * share_b for x, y in zip(a, b, strict=True))


def _contrast(a: tuple, b: tuple) -> float:
    def lum(c):
        ch = [v / 255 for v in c]
        ch = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in ch]
        return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _ink_on(bg: tuple) -> str:
    """White where it reaches 4.5:1 on bg, black where it doesn't. Every colour reaches at least
    4.58:1 against one of the two, so a number is always readable, on any shade of any category."""
    return "#ffffff" if _contrast(bg, (255, 255, 255)) >= 4.5 else "#000000"


def _alpha(hex_color: str, a: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{a})"


# ------------------------------------------------------------------- motion

# Runs inside a zero-size component iframe (same origin) and installs itself on
# the app page once. It shades the nav on scroll, shows the nav's Add button
# past the page's own, and plays the motion that answers a click.
# With reduced motion turned on, or if this never runs, nothing is hidden.
_FX_JS = """
<script type="text/plain" id="fx-src">
(function () {
  const w = window, d = document;
  if (w.__ledgerFx) { w.__ledgerFx.scan(); return; }
  const motion = !w.matchMedia('(prefers-reduced-motion: reduce)').matches;
  d.documentElement.classList.add('js');   // anything hidden by this script is scoped under html.js
  if (motion) d.documentElement.classList.add('fx');

  // An app screen keeps still: pages arrive whole and numbers arrive as they are. This
  // script shades the nav once you scroll, shows the nav's Add button once the page's own
  // has gone under it, and runs the motion that answers a click (further down).

  // Show the nav's Add button once the opening section's own button has scrolled under the nav.
  function updateNav(y) {
    const nav = d.querySelector('.st-key-gnav');
    if (nav) nav.classList.toggle('fx-scrolled', y > 8);
    const cta = d.querySelector('.st-key-cta_row');
    d.documentElement.classList.toggle('before-hero', !!cta && cta.getBoundingClientRect().bottom >= 56);
  }

  function scan() {
    updateNav(scroller ? scroller.scrollTop : w.scrollY);
  }

  let scroller = d.querySelector('[data-testid="stMain"]');
  let ticking = false;
  function onScroll() {
    if (ticking) return;
    ticking = true;
    w.requestAnimationFrame(() => {
      const y = scroller ? scroller.scrollTop : w.scrollY;
      updateNav(y);
      ticking = false;
    });
  }
  function bindScroll() {
    const s = d.querySelector('[data-testid="stMain"]');
    if (s && s !== scroller) { scroller = s; }
    if (scroller && !scroller.__fxScroll) { scroller.__fxScroll = true; scroller.addEventListener('scroll', onScroll, { passive: true }); }
    w.addEventListener('scroll', onScroll, { passive: true });
  }

  let queued = false;
  new w.MutationObserver(() => {
    if (queued) return;
    queued = true;
    w.requestAnimationFrame(() => { queued = false; bindScroll(); scan(); });
  }).observe(d.body, { childList: true, subtree: true });

  // ---- Opening a month on Analytics: the bar segment you clicked grows into the month's panel,
  // turning from the segment's colour into the panel's surface while the content settles in.
  const SPRING = 'cubic-bezier(.32,.72,0,1)';
  let pending = null, lastPanel = null;
  const slug = s => String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
  const byKey = k => d.querySelector('.st-key-' + k);   // keys are letters, digits, _ and -

  // Where a click on a segment is headed: its month's panel, and in it, its category's row.
  function aim(p) {
    const m = p.month, m_ = m.replace('-', '_'), s = slug(p.cat);
    const panel = byKey('an_detail_' + m), row = panel && byKey(`mdrow_${m_}_${s}`);
    return { panel, row, open: row && row.querySelector('.md-cat.open') ? row : null };
  }

  d.addEventListener('pointerdown', e => {
    const host = e.target.closest && e.target.closest('.st-key-tile_months');
    if (!host) return;
    const plot = host.querySelector('.nsewdrag');
    const area = plot ? plot.getBoundingClientRect() : null;
    for (const p of host.querySelectorAll('.bars .point path')) {
      const r = p.getBoundingClientRect();
      if (r.height > 1 && e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom) {
        drop(pending);                                   // an earlier click still waiting: let it go
        const pt = p.parentNode && p.parentNode.__data__;
        const group = p.closest('.trace');
        const trace = group && group.__data__ && group.__data__[0] && group.__data__[0].trace;
        const x = trace && trace.x && pt ? trace.x[pt.i] : '';
        const top = area ? Math.max(r.top, area.top) : r.top;
        pending = { left: r.left, top, width: r.width, height: r.bottom - top, color: w.getComputedStyle(p).fill,
                    t: performance.now(), month: String(x).slice(0, 7), cat: trace && (trace.meta || trace.name) };
        armClick(host, p, e);
        return;
      }
    }
  }, true);

  // Plotly sometimes drops a click on a bar (it only counts one once its own hover has caught up).
  // If it hasn't reported a selection shortly after the click, report the bar that was pressed.
  function armClick(host, path, down) {
    const gd = host.querySelector('.js-plotly-plot');
    if (!gd || !gd.on) return;
    if (!gd.__fxSel) { gd.__fxSel = true; gd.on('plotly_selected', () => { gd.__fxSelAt = performance.now(); }); }
    const pressedAt = performance.now();
    const up = u => {
      d.removeEventListener('pointerup', up, true);
      if (Math.hypot(u.clientX - down.clientX, u.clientY - down.clientY) > 6) { drop(pending); pending = null; return; }   // a drag
      lift();
      // Its category is already open: nothing will change on the server, so go to the row now.
      const mine = pending, a = mine && aim(mine);
      if (a && a.open && a.row) w.setTimeout(() => { if (pending === mine) intoRow(a.row); }, 140);
      w.setTimeout(() => {
        if ((gd.__fxSelAt || 0) > pressedAt) return;                                   // Plotly handled it
        const pt = path.parentNode && path.parentNode.__data__;
        const group = path.closest('.trace');
        const cd = group && group.__data__;
        const trace = cd && cd[0] && cd[0].trace;
        if (!pt || !trace) return;
        const c = trace.index, i = pt.i;
        const data = gd.data[c] || {};
        gd.emit('plotly_selected', { selections: [], points: [{
          curveNumber: c, pointNumber: i, pointIndex: i, x: data.x ? data.x[i] : pt.x, y: data.y ? data.y[i] : pt.y,
          label: data.x ? data.x[i] : pt.x, value: data.y ? data.y[i] : pt.y,
          customdata: data.customdata ? data.customdata[i] : undefined, data, fullData: gd._fullData[c] }] });
      }, 220);
    };
    d.addEventListener('pointerup', up, true);
  }

  // The instant feedback: the pressed segment lifts off the chart and waits for its month.
  function lift() {
    if (!motion || !pending || pending.ghost) return;
    const g = d.createElement('div');
    g.className = 'fx-ghost';
    Object.assign(g.style, { left: pending.left + 'px', top: pending.top + 'px', width: pending.width + 'px',
      height: pending.height + 'px', borderRadius: '7px', background: pending.color });
    d.body.appendChild(g);
    pending.ghost = g;
    pending.lift = g.animate([
      { transform: 'none', boxShadow: '0 0 0 0 rgba(0,0,0,0)', filter: 'brightness(1)' },
      { transform: 'scale(1.06) translateY(-4px)', boxShadow: '0 22px 44px -14px rgba(0,0,0,.55)', filter: 'brightness(1.12)' },
    ], { duration: 260, easing: SPRING, fill: 'forwards' });
    const mine = pending;
    w.setTimeout(() => { if (pending === mine) { drop(mine); pending = null; } }, 2500);   // nothing came of it
  }

  // A lifted segment that isn't going anywhere settles back into the chart.
  function drop(p) {
    if (!p || !p.ghost || p.dropped) return;
    p.dropped = true;
    const g = p.ghost;
    if (p.lift) p.lift.cancel();
    g.animate([
      { transform: 'scale(1.06) translateY(-4px)', opacity: 1 },
      { transform: 'none', opacity: 0 },
    ], { duration: 180, easing: 'ease-out', fill: 'forwards' }).onfinish = () => g.remove();
  }

  // The segment grows into its category's row in the open month, which then unfolds its expenses.
  // Streamlit rebuilds the list in steps as the row opens, so the ghost follows the row's live
  // position every frame rather than a position measured once.
  function intoRow(row) {
    const from = pending; pending = null;
    if (!from || !from.ghost) return;
    if (from.lift) from.lift.cancel();
    const g = from.ghost, t0 = performance.now(), dur = 620;
    const ease = t => 1 - Math.pow(1 - t, 4);
    let last = row.getBoundingClientRect(), follow = null;
    w.__fxRows = (w.__fxRows || 0) + 1;
    g.style.background = from.color;
    const step = now => {
      if (row.isConnected) last = row.getBoundingClientRect();
      // The page eases the row up under the nav. Like the ghost, it chases the row's live position:
      // a target measured once would be wrong by however much the list has still to change.
      if (follow === null && now - t0 > 60) follow = last.top < 70 || last.top > w.innerHeight * 0.55;
      if (follow && scroller) scroller.scrollTop += (last.top - 150) * 0.2;
      const t = Math.min(1, (now - t0) / dur), e = ease(t);
      const to = { left: last.left - 8, top: last.top - 6, width: last.width + 16, height: last.height + 12 };
      const mix = (a, b) => a + (b - a) * e;
      Object.assign(g.style, {
        left: mix(from.left, to.left) + 'px', top: mix(from.top, to.top) + 'px',
        width: mix(from.width, to.width) + 'px', height: mix(from.height, to.height) + 'px',
        borderRadius: mix(7, 14) + 'px', transform: `scale(${mix(1.06, 1)}) translateY(${mix(-4, 0)}px)`,
        boxShadow: `0 ${mix(22, 10)}px ${mix(44, 24)}px -14px rgba(0,0,0,${mix(.55, .2)})`,
        opacity: t < .5 ? 1 : Math.max(0, 1 - (t - .5) / .5),
      });
      if (t < 1) w.requestAnimationFrame(step); else { g.remove(); if (follow) settle(row); }
    };
    w.requestAnimationFrame(step);
  }

  // After the ghost has gone, keep the row in place for a moment more while its expenses finish unfolding.
  function settle(row) {
    const t0 = performance.now();
    const step = now => {
      if (!row.isConnected || !scroller) return;
      const err = row.getBoundingClientRect().top - 150;
      if (Math.abs(err) > 1) scroller.scrollTop += err * 0.2;
      if (now - t0 < 400) w.requestAnimationFrame(step);
    };
    w.requestAnimationFrame(step);
  }

  // Colours as the browser reports them ("rgb(…)" / "rgba(…)"), mixed by e in 0…1.
  function mixColor(a, b, e) {
    const p = c => (c.match(/[\\d.]+/g) || [0, 0, 0, 1]).map(Number).concat([1]).slice(0, 4);
    const x = p(a), y = p(b);
    const v = x.map((n, i) => n + (y[i] - n) * e);
    return `rgba(${v[0] | 0}, ${v[1] | 0}, ${v[2] | 0}, ${v[3].toFixed(3)})`;
  }

  // A new month: the segment grows into the month's panel, taking on the panel's surface, while the
  // panel's content settles in. Like intoRow, the ghost and the page follow the panel's live position,
  // because Streamlit is still adding the panel's rows while this runs.
  function morph(panel) {
    const from = pending; pending = null;
    const g = from.ghost;
    if (from.lift) from.lift.cancel();
    panel.classList.add('fx-morph');
    const surface = w.getComputedStyle(panel).backgroundColor;
    const t0 = performance.now(), dur = 720;
    const ease = t => 1 - Math.pow(1 - t, 4);
    let follow = false;
    panel.animate([
      { opacity: 0, transform: 'translateY(10px) scale(.985)', filter: 'blur(8px)' },
      { opacity: 0, transform: 'translateY(10px) scale(.985)', filter: 'blur(8px)', offset: 0.42 },
      { opacity: 1, transform: 'none', filter: 'blur(0)' },
    ], { duration: 820, easing: SPRING });
    // Bring the panel up under the nav when it's low or cut off, or when the row you clicked
    // would open too far down the screen to see its expenses. Decided while the rows arrive.
    const wants = (pr) => {
      const row = aim(from).row, fr = row && row.getBoundingClientRect();
      return pr.top > w.innerHeight * 0.5 || pr.top < 56 || !!(fr && fr.top > w.innerHeight * 0.55);
    };
    const chase = (pr) => {
      if (!scroller) return;
      const room = scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop;
      scroller.scrollTop += Math.max(-scroller.scrollTop, Math.min((pr.top - 84) * 0.2, room));
    };
    const step = now => {
      const pr = panel.getBoundingClientRect();
      const elapsed = now - t0;
      if (!follow && elapsed < 450 && wants(pr)) follow = true;
      if (follow) chase(pr);
      const t = Math.min(1, elapsed / dur), e = ease(t);
      const mix = (a, b) => a + (b - a) * e;
      const toH = Math.max(40, Math.min(pr.height, w.innerHeight - pr.top - 24));
      Object.assign(g.style, {
        left: mix(from.left, pr.left) + 'px', top: mix(from.top, pr.top) + 'px',
        width: mix(from.width, pr.width) + 'px', height: mix(from.height, toH) + 'px',
        borderRadius: mix(7, 28) + 'px', background: mixColor(from.color, surface, Math.min(1, e * 1.15)),
        transform: `scale(${mix(1.06, 1)}) translateY(${mix(-4, 0)}px)`,
        boxShadow: `0 ${mix(22, 30)}px ${mix(44, 60)}px ${mix(-14, -30)}px rgba(0,0,0,${mix(.55, .4)})`,
        opacity: t < .72 ? 1 : Math.max(0, 1 - (t - .72) / .28),
      });
      if (t < 1) { w.requestAnimationFrame(step); return; }
      g.remove();
      panel.classList.remove('fx-morph');
      if (follow) {                                   // hold the panel in place while the rest settles
        const t1 = performance.now();
        const hold = n => { chase(panel.getBoundingClientRect()); if (n - t1 < 400) w.requestAnimationFrame(hold); };
        w.requestAnimationFrame(hold);
      }
    };
    w.requestAnimationFrame(step);
  }

  // A month's category opening in place. Its expenses are always in the page, folded away, so a
  // click opens or closes it at once, before the server has answered; the answer then puts the same
  // classes on the same elements and nothing moves. Animated through max-height, not height: the
  // block is a flex item, and flex sizing ignores height.
  function fold(cat, open) {
    const wrap = cat.querySelector('.de-wrap');
    cat.__fxOpen = open;
    if (!wrap) { cat.classList.toggle('open', open); return; }
    const from = wrap.getBoundingClientRect().height;
    if (wrap.__fx) { wrap.__fx.cancel(); wrap.__fx = null; }
    cat.classList.toggle('open', open);
    if (!motion) return;
    const to = open ? wrap.scrollHeight : 0;
    if (Math.abs(to - from) < 1) return;
    const a = wrap.animate([{ maxHeight: from + 'px' }, { maxHeight: to + 'px' }],
                           { duration: open ? 480 : 360, easing: SPRING });
    wrap.__fx = a;
    a.onfinish = () => { if (wrap.__fx === a) wrap.__fx = null; };
    if (open && from < 1) wrap.querySelectorAll('.de-day').forEach((day, i) => day.animate(
      [{ opacity: 0, transform: 'translateY(-6px)' }, { opacity: 1, transform: 'none' }],
      { duration: 360, delay: Math.min(i, 8) * 28, easing: SPRING, fill: 'backwards' }));
  }

  // The row you clicked stays where you clicked it, even while a long list above it folds away, and
  // rises only as far as it takes to show its own expenses, never up under the nav.
  function steady(cat) {
    if (!scroller) return;
    const wrap = cat.querySelector('.de-wrap');
    const top0 = cat.getBoundingClientRect().top;
    const tall = wrap ? wrap.getBoundingClientRect().top - top0 + wrap.scrollHeight + 24 : 0;
    const goal = Math.max(Math.min(top0, w.innerHeight - tall), Math.min(top0, 84));
    const hold = at => { const err = cat.getBoundingClientRect().top - at; if (Math.abs(err) > .5) scroller.scrollTop += err; };
    if (!motion) { hold(goal); return; }
    // Scrolling yourself meanwhile takes over at once.
    let mine = false;
    const yours = () => { mine = true; };
    const opts = { passive: true, once: true };
    ['wheel', 'touchmove', 'keydown'].forEach(t => scroller.addEventListener(t, yours, opts));
    const done = () => ['wheel', 'touchmove', 'keydown'].forEach(t => scroller.removeEventListener(t, yours, opts));
    const t0 = performance.now(), ease = t => 1 - Math.pow(1 - t, 3);
    const step = now => {
      if (mine || !cat.isConnected || !cat.__fxOpen) { done(); return; }
      const t = Math.min(1, (now - t0) / 480);
      hold(top0 + (goal - top0) * ease(t));
      if (now - t0 < 560) w.requestAnimationFrame(step); else done();
    };
    w.requestAnimationFrame(step);
  }

  // Clicks here answer at once; the server catches up. Quick clicks can overtake its answers, so
  // while it is still working through them, an answer that arrives is taken for an earlier click,
  // not a change of mind; once it has finished, what it settled on has the last word.
  let asked = -1e9;                                // when a category row was last clicked here
  const shown = c => c.__fxOpen ?? c.classList.contains('open');
  function answering() {                           // null: this Streamlit gives no signal, so don't wait
    const app = d.querySelector('.stApp'), state = app && app.getAttribute('data-test-script-state');
    if (state == null) return null;
    const since = performance.now() - asked;      // the first second covers a slow trip to the server
    return since < 1000 || (state === 'running' && since < 8000);
  }
  // What the server last said about a row: its hidden button reads "Hide …" while the row is open.
  function said(cat) {
    const host = cat.closest('[class*="st-key-mdrow_"]'), b = host && host.querySelector('button');
    return b ? b.textContent.trim().startsWith('Hide ') : cat.classList.contains('open');
  }

  d.addEventListener('click', e => {
    const btn = e.target.closest && e.target.closest('[class*="st-key-mdrow_"] button');
    const host = btn && btn.closest('[class*="st-key-mdrow_"]');
    const cat = host && host.querySelector('.md-cat');
    const panel = cat && cat.closest('[class*="st-key-an_detail_"]');
    if (!panel) return;
    asked = performance.now();
    const opening = !shown(cat);
    panel.querySelectorAll('.md-cat').forEach(c => {
      if (c === cat) { c.classList.remove('dim'); fold(c, opening); return; }
      if (shown(c)) fold(c, false);
      c.classList.toggle('dim', opening);
    });
    if (opening) steady(cat);
  }, true);

  function watchAnalytics() {
    const panel = d.querySelector('[class*="st-key-an_detail_"]');
    const key = panel ? (panel.className.match(/st-key-an_detail_[^ ]+/) || [''])[0] : null;
    const live = motion && pending && pending.ghost && !pending.dropped && performance.now() - pending.t < 5000;
    if (key && key !== lastPanel) {               // a different month just opened
      lastPanel = key;
      if (live) { w.__fxMorphs = (w.__fxMorphs || 0) + 1; morph(panel); }
    }
    if (!panel) return;
    const wait = answering();
    const cats = [...panel.querySelectorAll('.md-cat')];
    cats.forEach(cat => {
      const open = cat.classList.contains('open');
      if (cat.__fxOpen === undefined) { cat.__fxOpen = open; return; }     // first sight: leave it as it is
      if (wait) {                                  // still answering clicks: keep what was asked for
        if (open !== cat.__fxOpen) cat.classList.toggle('open', cat.__fxOpen);
        return;
      }
      const want = wait === null ? open : said(cat);
      if (want === cat.__fxOpen && open === want) return;
      // Opened or closed by the server, not by a click here (a click on a colour in the chart), or it
      // settled on something else than the page showed: from how it looked, animate to its state.
      cat.classList.toggle('open', cat.__fxOpen);
      fold(cat, want);
      // A segment of the month that was already open: it grows into the row that just opened.
      if (want && pending && pending.ghost && !pending.dropped) {
        const a = aim(pending);
        if (a.row && a.row.contains(cat)) intoRow(a.row);
      }
    });
    const any = cats.some(c => c.__fxOpen);        // the others dim while one is open
    cats.forEach(c => { if (c.__fxOpen !== undefined) c.classList.toggle('dim', any && !c.__fxOpen); });
    if (wait) { clearTimeout(recheck); recheck = setTimeout(queueWatch, 200); }
  }

  let watchQueued = false, recheck = 0;
  function queueWatch() {
    if (watchQueued) return;
    watchQueued = true;
    w.requestAnimationFrame(() => { watchQueued = false; watchAnalytics(); });
  }
  new w.MutationObserver(queueWatch).observe(d.body, { childList: true, subtree: true, attributes: true,
                                                        attributeFilter: ['class', 'data-test-script-state'] });

  // Screen readers (8.1): the account button shows only an initial, so it gets a name; and
  // Streamlit's icons are ligature text ("edit", "delete") that would be read out before the label.
  function nameThings() {
    const b = d.querySelector('.st-key-acct button');
    if (b && !b.getAttribute('aria-label')) b.setAttribute('aria-label', 'Your account');
    d.querySelectorAll('[data-testid="stIconMaterial"]:not([aria-hidden])').forEach(i => i.setAttribute('aria-hidden', 'true'));
  }
  new w.MutationObserver(nameThings).observe(d.body, { childList: true, subtree: true });
  nameThings();

  // Expense dialogs (5.2): the cursor starts in Amount, with the number keyboard on phones.
  function prepAmount() {
    d.querySelectorAll('[data-testid="stDialog"] input[aria-label^="Amount"]').forEach(el => {
      el.setAttribute('inputmode', 'decimal');
      if (el.__fxFocused) return;
      el.__fxFocused = true;
      w.setTimeout(() => { if (el.isConnected && !el.value) el.focus({ preventScroll: true }); }, 60);
    });
  }
  // Sign-in pages: email fields get the email keyboard on phones, with no capital letters or spelling fixes.
  function prepAuth() {
    d.querySelectorAll('.st-key-auth_card input[aria-label="Email"]:not([inputmode="email"])').forEach(el => {
      el.setAttribute('inputmode', 'email');
      el.setAttribute('autocapitalize', 'none');
      el.setAttribute('autocorrect', 'off');
      el.setAttribute('spellcheck', 'false');
    });
  }
  // The invisible helper frames (this script's host, the cookie writers) are out of the Tab order and
  // hidden from screen readers: a keyboard would otherwise stop on nothing, twice per page.
  function prepFrames() {
    d.querySelectorAll('iframe:not([tabindex="-1"])').forEach(f => {
      const r = f.getBoundingClientRect();
      if (r.width > 1 && r.height > 1) return;
      f.setAttribute('tabindex', '-1');
      f.setAttribute('aria-hidden', 'true');
    });
  }
  new w.MutationObserver(() => { prepAmount(); prepAuth(); prepFrames(); }).observe(d.body, { childList: true, subtree: true });
  prepAuth();
  prepFrames();

  // A form button on the sign-in pages says it's working ("Signing in…") from the press until the server
  // answers, and can't be pressed again meanwhile: a double click would otherwise count a wrong password
  // twice toward the lockout. Streamlit redraws the button with the same attributes, so this clears them.
  const BUSY = { 'Sign in': 'Signing in…', 'Create account': 'Sending link…', 'Send reset link': 'Sending…',
                 'Save new password': 'Saving…' };
  let busyAt = 0, sawRun = false, refocus = false;
  function clearBusy() {
    d.querySelectorAll('button[data-busy]').forEach(b => ['data-busy', 'aria-busy', 'aria-disabled'].forEach(a => b.removeAttribute(a)));
    busyAt = 0;
    // A failed sign-in puts the cursor back in Password (emptied), rather than nowhere.
    const pw = refocus && d.querySelector('.auth-error') && d.querySelector('.st-key-si_pw input');
    if (pw && !pw.value) pw.focus();
    refocus = false;
  }
  function checkBusy() {
    if (!busyAt) return;
    const app = d.querySelector('.stApp'), state = app && app.getAttribute('data-test-script-state');
    if (state === 'running') sawRun = true;
    const since = performance.now() - busyAt;
    if (!d.querySelector('button[data-busy]') || since > 20000 || (state === 'notRunning' && (sawRun || since > 1500))) {
      clearBusy();
      return;
    }
    w.setTimeout(checkBusy, 80);
  }
  d.addEventListener('click', e => {
    const b = e.target.closest && e.target.closest('.st-key-auth_card button');
    if (!b) return;
    if (b.hasAttribute('data-busy')) { e.preventDefault(); e.stopImmediatePropagation(); return; }
    if (!b.matches('[data-testid="stBaseButton-primaryFormSubmit"]')) return;
    const label = (b.textContent || '').trim();
    b.setAttribute('data-busy', BUSY[label] || label);
    b.setAttribute('aria-busy', 'true');
    b.setAttribute('aria-disabled', 'true');
    busyAt = performance.now(); sawRun = false; refocus = label === 'Sign in';
    w.setTimeout(checkBusy, 80);
  }, true);

  // Enter in Email or Password signs in. The sign-in form's own Enter is off, because a form's Enter
  // presses its first button, and there that's "Forgot password?" (it comes first, where it's seen).
  d.addEventListener('keydown', e => {
    if (e.key !== 'Enter' || e.isComposing || e.shiftKey || e.altKey || e.metaKey || e.ctrlKey) return;
    const el = e.target;
    const form = el.tagName === 'INPUT' && el.closest && el.closest('.st-key-auth_card [data-testid="stForm"]');
    const go = form && form.querySelector('.st-key-FormSubmitter-sign_in-Sign-in button');
    if (!go) return;
    e.preventDefault();
    if (go.hasAttribute('data-busy')) return;
    el.blur();                         // Streamlit takes what was typed when the field lets go
    w.setTimeout(() => { if (go.isConnected) go.click(); }, 0);
  }, true);

  // New expense: Enter in Amount moves on to Description; Enter in Description saves. Streamlit takes
  // the typed value first (its own Enter handler runs before this one), then Add is pressed once the
  // app has caught up, so the category guess is in place.
  d.addEventListener('keydown', e => {
    if (e.key !== 'Enter' || e.isComposing || e.shiftKey || e.altKey || e.metaKey || e.ctrlKey) return;
    const el = e.target, dlg = el.closest && el.closest('[data-testid="stDialog"]');
    const add = dlg && dlg.querySelector('.st-key-add_submit button');
    if (!add || el.tagName !== 'INPUT') return;
    // Adding past expenses, Enter carries on to the next one; otherwise it adds and closes.
    const go = dlg.querySelector('.add-past') ? '.st-key-add_another button' : '.st-key-add_submit button';
    const label = el.getAttribute('aria-label') || '';
    if (label.startsWith('Amount')) {
      const desc = dlg.querySelector('input[aria-label="Description"]');
      if (desc) { e.preventDefault(); desc.focus(); }
    } else if (label === 'Description') {
      const t0 = performance.now();
      const press = () => {
        const busy = d.querySelector('[data-testid="stStatusWidgetRunningIcon"]');
        if (busy && performance.now() - t0 < 2000) { w.setTimeout(press, 60); return; }
        const b = d.querySelector('[data-testid="stDialog"] ' + go);
        if (b && !b.disabled) b.click();
      };
      w.setTimeout(press, 120);
    }
  });

  // Clicking or tapping an expense opens Edit: the click goes to the row's own Edit button.
  // A tapped calendar day shows its total in the line under the calendar (touch has no hover).
  d.addEventListener('click', e => {
    const t = e.target;
    if (!t.closest) return;
    const day = t.closest('.cal-d[title]');
    if (day) {
      const box = day.closest('[data-testid="stMarkdownContainer"]');
      const hint = box && box.querySelector('.md-hint');
      if (hint && day.getAttribute('title')) {
        box.querySelectorAll('.cal-d.picked').forEach(c => c.classList.remove('picked'));
        day.classList.add('picked');
        hint.textContent = day.getAttribute('title') + '.';
      }
      return;
    }
    const row = t.closest('[class*="st-key-txrow_"]');
    if (!row || t.closest('button, a, input, [role="button"]')) return;
    const edit = row.querySelector('[class*="st-key-txedit_"] button');
    if (edit) edit.click();
  });

  w.__ledgerFx = { scan, state: () => ({ motion, pending: !!pending, ghost: !!(pending && pending.ghost), lastPanel, ghosts: d.querySelectorAll('.fx-ghost').length }) };
  bindScroll();
  scan();
})();
</script>
<script>
// Run the code above in the page itself, not in this frame: Streamlit replaces this frame
// (after signing in, between pages), and the browser stops calling back into code that
// belongs to a removed frame, which would leave tiles waiting to be revealed forever.
(function () {
  const w = window.parent;
  if (w.__ledgerFx) { w.__ledgerFx.scan(); return; }
  const s = w.document.createElement('script');
  s.id = 'ledger-fx';
  s.textContent = document.getElementById('fx-src').textContent;
  w.document.head.appendChild(s);
})();
</script>
"""


def fx() -> None:
    with st.container(key="fxhost"):
        components.html(_FX_JS, height=0)


log = logging.getLogger("ledger.app")
PRIVACY_FILE = Path(__file__).with_name("PRIVACY.md")


def privacy_doc(with_title: bool = False) -> None:
    """PRIVACY.md, the one copy of the policy: shown signed in (views/privacy.py) and signed out (?privacy)."""
    text = PRIVACY_FILE.read_text(encoding="utf-8")
    if not with_title and text.startswith("# "):
        text = text.split("\n", 1)[1]        # the page's own heading says Privacy
    with st.container(key="privacy_doc"):
        st.markdown(text)


def error_screen(exc: BaseException) -> None:
    """When a page breaks: say so plainly, keep the way out, and log the details on the server under a
    short code the person can quote. Only the traceback is logged, never the page's data."""
    ref = secrets.token_hex(3)
    log.error("page failed [%s]: %s", ref, type(exc).__name__, exc_info=exc)
    try:
        inject_css()            # the page may have broken before its styles were in
    except Exception:           # noqa: BLE001 - the message below must show whatever else is broken
        pass
    st.markdown(
        '<div class="empty err-card" role="alert"><h3>Something went wrong on this page</h3>'
        '<p class="muted">Nothing you saved is lost. Try again, or go back to Overview. '
        f'If it keeps happening, mention code <b>{ref}</b>.</p></div>',
        unsafe_allow_html=True,
    )
    with st.container(key="err_actions", horizontal=True, gap="small"):
        st.button("Try again", type="primary", key="err_retry")     # a click reruns the page
        st.page_link("views/overview.py", label="Go to Overview")


def setup() -> pd.DataFrame:
    """Call at the top of every page: theme, CSS, navigation, fresh data for the signed-in user."""
    theme_name()
    inject_css()
    reopen_add()
    nav()
    fx()
    auth.cookie_sync()
    if msg := st.session_state.pop("toast", None):
        st.toast(msg, icon=":material/check_circle:")
    return load_expenses()
