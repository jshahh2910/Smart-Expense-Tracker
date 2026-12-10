"""Shared design system for the Smart Expense Tracker.

Everything visual lives here: theme tokens (light / dark), global CSS,
the Plotly chart template, and small HTML components reused by every page.
"""

from __future__ import annotations

import html
from datetime import datetime

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

CSV_PATH = "expenses.csv"
CATEGORIES = ["Food & Drinks", "Shopping", "Entertainment", "Transport", "Services", "Other"]
PAYMENT_METHODS = ["UPI", "Card", "Cash", "Net Banking"]

# ---------------------------------------------------------------- theme tokens

THEMES = {
    "light": {
        "bg": "#f5f5f7",
        "surface": "rgba(255,255,255,0.78)",
        "surface_solid": "#ffffff",
        "elevated": "#ffffff",
        "border": "rgba(0,0,0,0.06)",
        "hairline": "rgba(0,0,0,0.08)",
        "text": "#1d1d1f",
        "text2": "#6e6e73",
        "text3": "#a1a1a6",
        "accent": "#0071e3",
        "accent_soft": "rgba(0,113,227,0.10)",
        "positive": "#248a3d",
        "negative": "#d70015",
        "input": "#ffffff",
        "shadow": "0 1px 2px rgba(0,0,0,0.04), 0 8px 28px rgba(0,0,0,0.06)",
        "glow": "radial-gradient(1200px 500px at 10% -10%, rgba(0,113,227,0.07), transparent 60%),"
                "radial-gradient(900px 400px at 100% 0%, rgba(175,82,222,0.06), transparent 60%)",
        "grid": "rgba(0,0,0,0.06)",
    },
    "dark": {
        "bg": "#000000",
        "surface": "rgba(28,28,30,0.72)",
        "surface_solid": "#1c1c1e",
        "elevated": "#2c2c2e",
        "border": "rgba(255,255,255,0.08)",
        "hairline": "rgba(255,255,255,0.10)",
        "text": "#f5f5f7",
        "text2": "#a1a1a6",
        "text3": "#6e6e73",
        "accent": "#2997ff",
        "accent_soft": "rgba(41,151,255,0.16)",
        "positive": "#30d158",
        "negative": "#ff453a",
        "input": "#1c1c1e",
        "shadow": "0 1px 2px rgba(0,0,0,0.5), 0 8px 28px rgba(0,0,0,0.35)",
        "glow": "radial-gradient(1200px 500px at 10% -10%, rgba(41,151,255,0.12), transparent 60%),"
                "radial-gradient(900px 400px at 100% 0%, rgba(191,90,242,0.10), transparent 60%)",
        "grid": "rgba(255,255,255,0.07)",
    },
}

# Category colours follow the Apple system palette (light, dark variants).
CATEGORY_STYLE = {
    "Food & Drinks": {"light": "#ff9500", "dark": "#ff9f0a", "icon": "fork"},
    "Shopping": {"light": "#30b0c7", "dark": "#40c8e0", "icon": "bag"},
    "Entertainment": {"light": "#af52de", "dark": "#bf5af2", "icon": "ticket"},
    "Transport": {"light": "#007aff", "dark": "#0a84ff", "icon": "car"},
    "Services": {"light": "#5856d6", "dark": "#5e5ce6", "icon": "bolt"},
    "Other": {"light": "#8e8e93", "dark": "#98989d", "icon": "dots"},
}

ICONS = {
    "fork": '<path d="M7 3v8a2 2 0 0 0 2 2v8M11 3v8M9 3v6M17 21V3c-2 1-3 3.5-3 7h3"/>',
    "bag": '<path d="M5 8h14l-1 12H6L5 8Z"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/>',
    "ticket": '<path d="M4 7h16v3a2 2 0 0 0 0 4v3H4v-3a2 2 0 0 0 0-4V7Z"/><path d="M14 7v10" stroke-dasharray="2 2"/>',
    "car": '<path d="M5 16V11l2-5h10l2 5v5"/><path d="M4 16h16v2H4z"/><circle cx="8" cy="13" r=".8"/><circle cx="16" cy="13" r=".8"/>',
    "bolt": '<path d="M13 3 5 14h6l-1 7 8-11h-6l1-7Z"/>',
    "dots": '<circle cx="6" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="18" cy="12" r="1"/>',
    "spark": '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6"/>',
    "trend_up": '<path d="M4 16l6-6 4 4 6-6"/><path d="M15 8h5v5"/>',
    "trend_down": '<path d="M4 8l6 6 4-4 6 6"/><path d="M15 16h5v-5"/>',
    "receipt": '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3Z"/><path d="M9 8h6M9 12h6"/>',
    "target": '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/><circle cx="12" cy="12" r=".8"/>',
    "repeat": '<path d="M17 2l3 3-3 3"/><path d="M4 11V9a4 4 0 0 1 4-4h12"/><path d="M7 22l-3-3 3-3"/><path d="M20 13v2a4 4 0 0 1-4 4H4"/>',
}


def theme_name() -> str:
    if "theme" not in st.session_state:
        # Follow the browser's preference on first load when available.
        try:
            st.session_state.theme = st.context.theme.type or "light"
        except Exception:
            st.session_state.theme = "light"
    return st.session_state.theme


def tokens() -> dict:
    return THEMES[theme_name()]


def cat_color(category: str) -> str:
    style = CATEGORY_STYLE.get(category, CATEGORY_STYLE["Other"])
    return style[theme_name()]


def icon(name: str, size: int = 18, stroke: float = 1.8) -> str:
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</svg>'
    )


def cat_icon(category: str, size: int = 36) -> str:
    color = cat_color(category)
    name = CATEGORY_STYLE.get(category, CATEGORY_STYLE["Other"])["icon"]
    return (
        f'<span class="cat-icon" style="width:{size}px;height:{size}px;'
        f'background:{color}1f;color:{color}">{icon(name, int(size * 0.5))}</span>'
    )


# ---------------------------------------------------------------------- data

def load_expenses() -> pd.DataFrame:
    """Read the CSV fresh every run so all pages always agree."""
    try:
        df = pd.read_csv(CSV_PATH)
    except FileNotFoundError:
        df = pd.DataFrame(columns=["amount", "category", "description", "date", "payment_method"])
    df.columns = ["amount", "category", "description", "date", "payment_method"][: len(df.columns)]
    df["row"] = range(1, len(df) + 1)  # 1-based CSV row used by expense_manager.delete_expense
    df["amount"] = pd.to_numeric(df["amount"], errors="coerce").fillna(0.0)
    df["category"] = df["category"].astype(str).str.strip().replace({"Food": "Food & Drinks"})
    df["description"] = df["description"].fillna("").astype(str).str.strip()
    df["date"] = pd.to_datetime(df["date"], format="mixed", dayfirst=True, errors="coerce")
    return df


def money(value: float, decimals: int = 0) -> str:
    return f"₹{value:,.{decimals}f}"


# ----------------------------------------------------------------------- CSS

def inject_css() -> None:
    t = tokens()
    st.markdown(
        f"""
<style>
:root {{
  --bg:{t['bg']}; --surface:{t['surface']}; --surface-solid:{t['surface_solid']};
  --elevated:{t['elevated']}; --border:{t['border']}; --hairline:{t['hairline']};
  --text:{t['text']}; --text2:{t['text2']}; --text3:{t['text3']};
  --accent:{t['accent']}; --accent-soft:{t['accent_soft']};
  --positive:{t['positive']}; --negative:{t['negative']};
  --input:{t['input']}; --shadow:{t['shadow']};
  --font: -apple-system, BlinkMacSystemFont, "SF Pro Display", "SF Pro Text", "Inter", "Helvetica Neue", Arial, sans-serif;
  --ease: cubic-bezier(.2,.8,.2,1);
}}

html, body, .stApp, [data-testid="stAppViewContainer"] {{
  background: var(--bg) !important; color: var(--text);
  font-family: var(--font) !important; -webkit-font-smoothing: antialiased;
  transition: background .45s var(--ease), color .45s var(--ease);
}}
.stApp::before {{
  content:""; position:fixed; inset:0; pointer-events:none; z-index:0;
  background:{t['glow']};
}}
.stApp p, .stApp label, .stApp span, .stApp div, .stApp button, .stApp input {{ font-family: var(--font); }}
.stApp [data-testid="stIconMaterial"] {{ font-family: "Material Symbols Rounded" !important; }}
[data-testid="stMarkdownContainer"] p {{ color: var(--text); }}
[data-testid="stMarkdownContainer"] p.page-sub, [data-testid="stMarkdownContainer"] p.section-sub, [data-testid="stMarkdownContainer"] p.muted {{ color: var(--text2) !important; }}
.stApp .st-key-theme_toggle .stButton > button, .stApp .st-key-theme_toggle button {{ width: 40px !important; height: 40px !important; padding: 0 !important; border-radius: 50% !important; float:right; }}
.page-head {{ margin-bottom: 28px; }}

/* ---------- chrome ---------- */
header[data-testid="stHeader"] {{
  background: color-mix(in srgb, var(--bg) 72%, transparent) !important;
  backdrop-filter: saturate(180%) blur(20px); -webkit-backdrop-filter: saturate(180%) blur(20px);
  border-bottom: 1px solid var(--border);
}}
[data-testid="stDecoration"], #MainMenu, [data-testid="stMainMenu"], [data-testid="stAppDeployButton"], [data-testid="stToolbarActions"], footer {{ display:none !important; }}
.block-container {{ max-width: 1120px !important; padding-top: 4.6rem !important; padding-bottom: 5rem !important; }}

/* top navigation pills */
header [data-testid="stTopNavLink"], header a[href] {{ border-radius: 999px !important; }}
header [data-testid="stTopNavLink"] span, header a[href] span {{
  color: var(--text2) !important; font-weight: 500; font-size: 14px; letter-spacing:-.01em;
}}
header [data-testid="stTopNavLink"]:hover, header a[href]:hover {{ background: var(--accent-soft) !important; }}
header [data-testid="stTopNavLink"][aria-current="page"], header a[aria-current="page"] {{ background: var(--text) !important; }}
header a[href] p {{ color: var(--text2) !important; font-size:14px !important; font-weight:500; }}
header [data-testid="stTopNavLink"][aria-current="page"] span, header a[aria-current="page"] span, header a[aria-current="page"] p {{ color: var(--bg) !important; }}

/* page entrance */
.block-container > div {{ animation: rise .6s var(--ease) both; }}
@keyframes rise {{ from {{ opacity:0; transform: translateY(10px); }} to {{ opacity:1; transform:none; }} }}

/* ---------- typography ---------- */
.eyebrow {{ font-size:13px; font-weight:600; letter-spacing:.02em; color:var(--accent); text-transform:uppercase; margin-bottom:6px; }}
.page-title {{ font-size: clamp(36px, 5vw, 56px); line-height:1.04; font-weight:700; letter-spacing:-.035em; color:var(--text); margin:0; }}
.page-sub {{ font-size: 19px; line-height:1.45; color: var(--text2); margin: 12px 0 0; max-width: 620px; letter-spacing:-.01em; }}
.section-title {{ font-size: 24px; font-weight:650; letter-spacing:-.025em; color:var(--text); margin: 0; }}
.section-sub {{ font-size: 14px; color: var(--text2); margin: 4px 0 0; }}
.section {{ margin: 44px 0 16px; }}
.muted {{ color: var(--text2); }}

/* ---------- cards ---------- */
.card {{
  background: var(--surface); border:1px solid var(--border); border-radius: 22px;
  box-shadow: var(--shadow); padding: 22px 24px;
  backdrop-filter: saturate(180%) blur(24px); -webkit-backdrop-filter: saturate(180%) blur(24px);
  transition: transform .35s var(--ease), box-shadow .35s var(--ease), background .45s var(--ease);
}}
.card:hover {{ transform: translateY(-2px); }}
.stat-label {{ font-size: 13px; color: var(--text2); font-weight:500; display:flex; align-items:center; gap:6px; }}
.stat-value.small {{ font-size: 22px !important; line-height: 1.25; }}
.stat-value {{ font-size: 30px; font-weight: 650; letter-spacing:-.03em; color: var(--text); margin-top: 8px; font-variant-numeric: tabular-nums; }}
.stat-foot {{ font-size: 12.5px; color: var(--text3); margin-top: 4px; }}
.dot {{ width:8px; height:8px; border-radius:50%; display:inline-block; }}

.hero {{
  border-radius: 28px; padding: 34px 36px; position:relative; overflow:hidden;
  background: var(--surface); border:1px solid var(--border); box-shadow: var(--shadow);
}}
.hero-amount {{ font-size: clamp(48px, 7vw, 80px); font-weight: 700; letter-spacing: -.045em; line-height:1; color:var(--text); font-variant-numeric: tabular-nums; }}
.hero-amount small {{ font-size: .42em; color: var(--text3); font-weight:600; letter-spacing:-.02em; }}
.hero-amount.compact {{ font-size: 36px; letter-spacing: -.03em; }}
.hero-label {{ font-size: 15px; color: var(--text2); margin-bottom: 14px; font-weight:500; }}
.chip {{ display:inline-flex; align-items:center; gap:6px; padding: 5px 11px; border-radius:999px; font-size: 13px; font-weight:600; }}
.chip.up {{ color: var(--negative); background: color-mix(in srgb, var(--negative) 12%, transparent); }}
.chip.down {{ color: var(--positive); background: color-mix(in srgb, var(--positive) 12%, transparent); }}
.chip.neutral {{ color: var(--text2); background: var(--hairline); }}

/* spending strip (stacked bar) */
.strip {{ display:flex; height:10px; border-radius:999px; overflow:hidden; gap:3px; margin: 26px 0 14px; }}
.strip span {{ height:100%; border-radius: 999px; animation: grow .9s var(--ease) both; transform-origin:left; }}
@keyframes grow {{ from {{ transform: scaleX(0); }} to {{ transform: scaleX(1); }} }}
.legend {{ display:flex; flex-wrap:wrap; gap: 8px 18px; font-size: 13px; color: var(--text2); }}
.legend b {{ color: var(--text); font-weight:600; margin-left:4px; }}

/* transaction list */
.tx-group {{ font-size: 13px; font-weight:600; color: var(--text2); padding: 18px 4px 8px; }}
.tx {{ display:flex; align-items:center; gap: 14px; padding: 12px 6px; border-bottom: 1px solid var(--hairline); transition: background .2s; border-radius: 12px; }}
.tx:last-child {{ border-bottom:none; }}
.tx:hover {{ background: var(--accent-soft); }}
.tx-main {{ flex:1; min-width:0; }}
.tx-title {{ font-size: 15px; font-weight: 550; color: var(--text); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; text-transform: capitalize; }}
.tx-meta {{ font-size: 13px; color: var(--text2); margin-top: 1px; }}
.tx-amt {{ font-size: 15px; font-weight: 600; color: var(--text); font-variant-numeric: tabular-nums; }}
.cat-icon {{ display:inline-flex; align-items:center; justify-content:center; border-radius: 11px; flex-shrink:0; }}

/* horizontal meters */
.meter-row {{ display:grid; grid-template-columns: 36px 1fr auto; gap: 14px; align-items:center; padding: 10px 0; }}
.meter-name {{ font-size: 14px; font-weight:550; color: var(--text); display:flex; justify-content:space-between; margin-bottom:7px; }}
.meter-name span {{ color: var(--text2); font-weight:500; }}
.meter {{ height: 7px; background: var(--hairline); border-radius:999px; overflow:hidden; }}
.meter i {{ display:block; height:100%; border-radius:999px; animation: grow 1s var(--ease) both; transform-origin:left; }}
.meter-amt {{ font-size: 14px; font-weight:600; color: var(--text); font-variant-numeric: tabular-nums; min-width: 76px; text-align:right; }}

/* insight tiles */
.insight {{ margin-bottom: 16px; display:flex; gap: 14px; align-items:flex-start; }}
.insight-icon {{ width: 38px; height:38px; border-radius: 12px; display:flex; align-items:center; justify-content:center; flex-shrink:0; }}
.insight-title {{ font-size: 15px; font-weight: 600; color: var(--text); letter-spacing:-.01em; }}
.insight-body {{ font-size: 14px; color: var(--text2); margin-top: 3px; line-height: 1.5; }}

/* progress ring */
.ring-wrap {{ display:flex; align-items:center; gap: 26px; }}
.ring circle {{ transition: stroke-dashoffset 1.2s var(--ease); }}

/* ---------- native widgets ---------- */
.stApp label, [data-testid="stWidgetLabel"] p {{ color: var(--text2) !important; font-size: 13px !important; font-weight: 500 !important; }}
[data-baseweb="input"], [data-baseweb="select"] > div, [data-baseweb="textarea"], .stDateInput > div > div {{
  background: var(--input) !important; border: 1px solid var(--hairline) !important; border-radius: 12px !important;
  transition: border-color .2s, box-shadow .2s;
}}
[data-baseweb="input"]:focus-within, [data-baseweb="select"] > div:focus-within {{
  border-color: var(--accent) !important; box-shadow: 0 0 0 4px var(--accent-soft) !important;
}}
[data-baseweb="input"] input, [data-baseweb="select"] div, [data-baseweb="textarea"] textarea {{ color: var(--text) !important; background: transparent !important; -webkit-text-fill-color: var(--text) !important; }}
[data-baseweb="select"] svg {{ color: var(--text2) !important; }}
[data-baseweb="popover"] > div, [data-baseweb="menu"], ul[role="listbox"] {{ background: var(--elevated) !important; border-radius: 14px !important; border: 1px solid var(--border) !important; }}
ul[role="listbox"] li, [data-baseweb="menu"] li {{ color: var(--text) !important; background: transparent !important; }}
ul[role="listbox"] li:hover, [data-baseweb="menu"] li:hover, ul[role="listbox"] li[aria-selected="true"] {{ background: var(--accent-soft) !important; }}
[data-baseweb="tag"] {{ background: var(--accent-soft) !important; border-radius: 999px !important; }}
[data-baseweb="tag"] span {{ color: var(--accent) !important; }}
[data-baseweb="calendar"], [data-baseweb="calendar"] > div, [data-baseweb="datepicker"] {{ background: var(--elevated) !important; color: var(--text) !important; }}
[data-baseweb="calendar"] * {{ color: var(--text); }}
[data-baseweb="calendar"] [aria-disabled="true"] {{ opacity: .3 !important; }}
[data-baseweb="calendar"] [aria-selected="true"] div {{ background: var(--accent) !important; color:#fff !important; }}

.stButton > button, .stFormSubmitButton > button, [data-testid="stPopover"] > div > button {{
  border-radius: 999px !important; font-weight: 600 !important; padding: 8px 20px !important;
  border: 1px solid var(--hairline) !important; background: var(--surface-solid) !important; color: var(--text) !important;
  transition: transform .15s var(--ease), background .2s, box-shadow .2s !important; box-shadow: none !important;
}}
.stButton > button:hover, .stFormSubmitButton > button:hover {{ background: var(--accent-soft) !important; border-color: transparent !important; }}
.stButton > button:active, .stFormSubmitButton > button:active {{ transform: scale(.97); }}
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primaryFormSubmit"], .stFormSubmitButton > button[kind="primary"] {{
  background: var(--accent) !important; color: #fff !important; border-color: transparent !important;
}}
.stButton > button[kind="primary"]:hover, .stFormSubmitButton > button:hover[kind^="primary"] {{ filter: brightness(1.08); }}
.stButton > button[kind="tertiary"] {{ background: transparent !important; border: none !important; color: var(--accent) !important; padding: 4px 8px !important; }}
.stButton > button p, .stFormSubmitButton > button p {{ color: inherit !important; font-size: 14px !important; }}

[data-testid="stForm"] {{ border: none !important; padding: 0 !important; }}

/* segmented control & pills */
[data-testid="stButtonGroup"] button {{
  border-radius: 999px !important; background: transparent !important; border: 1px solid var(--hairline) !important; color: var(--text2) !important;
}}
[data-testid="stButtonGroup"] button[kind$="Active"], [data-testid="stButtonGroup"] button[aria-checked="true"], [data-testid="stButtonGroup"] button[aria-pressed="true"] {{
  background: var(--text) !important; color: var(--bg) !important; border-color: transparent !important;
}}
[data-testid="stButtonGroup"] button p {{ color: inherit !important; font-size: 13px !important; font-weight: 550; }}

/* containers with border -> cards */
[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"]) {{ border-radius: 22px; }}
.st-key-card, [class*="st-key-card"] {{
  background: var(--surface) !important; border:1px solid var(--border) !important; border-radius: 22px !important;
  box-shadow: var(--shadow); padding: 22px 24px !important;
  backdrop-filter: saturate(180%) blur(24px);
}}

/* dialog */
[data-testid="stDialog"] [role="dialog"] {{
  background: var(--elevated) !important; border-radius: 26px !important; border: 1px solid var(--border) !important;
  box-shadow: 0 30px 80px rgba(0,0,0,.25) !important;
}}
[data-testid="stDialog"] [role="dialog"] h2, [data-testid="stDialog"] [role="dialog"] div {{ color: var(--text); }}
[data-testid="stDialog"] button[aria-label="Close"] svg {{ color: var(--text2); }}

/* alerts / expanders */
[data-testid="stAlert"] {{ border-radius: 16px !important; }}
[data-testid="stExpander"] details {{ background: var(--surface) !important; border: 1px solid var(--border) !important; border-radius: 18px !important; }}
[data-testid="stExpander"] summary p {{ color: var(--text) !important; font-weight: 550; }}
[data-testid="stToast"] {{ background: var(--elevated) !important; color: var(--text) !important; border-radius: 16px !important; }}

/* plotly background */
.js-plotly-plot .plotly .main-svg {{ background: transparent !important; }}
[data-testid="stPlotlyChart"] {{ border-radius: 18px; }}

hr {{ border-color: var(--hairline) !important; }}
@media (max-width: 640px) {{ .hero {{ padding: 26px 22px; }} .card {{ padding: 18px; }} }}
</style>
""",
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------- components

def _toggle_theme() -> None:
    st.session_state.theme = "dark" if theme_name() == "light" else "light"


def page_header(eyebrow: str, title: str, subtitle: str = "") -> None:
    left, right = st.columns([10, 1], vertical_alignment="top")
    with left:
        sub = f'<p class="page-sub">{subtitle}</p>' if subtitle else ""
        st.markdown(
            f'<div class="page-head"><div class="eyebrow">{eyebrow}</div><h1 class="page-title">{title}</h1>{sub}</div>',
            unsafe_allow_html=True,
        )
    with right:
        is_dark = theme_name() == "dark"
        st.button(
            "",
            icon=":material/light_mode:" if is_dark else ":material/dark_mode:",
            key="theme_toggle",
            on_click=_toggle_theme,
            help="Switch to light mode" if is_dark else "Switch to dark mode",
        )


def section(title: str, subtitle: str = "") -> None:
    sub = f'<p class="section-sub">{subtitle}</p>' if subtitle else ""
    st.markdown(f'<div class="section"><h2 class="section-title">{title}</h2>{sub}</div>', unsafe_allow_html=True)


def stat_card(label: str, value: str, foot: str = "", color: str | None = None) -> str:
    size = " small" if not any(ch.isdigit() for ch in value) else ""
    dot = f'<span class="dot" style="background:{color}"></span>' if color else ""
    foot_html = f'<div class="stat-foot">{foot}</div>' if foot else ""
    return (
        f'<div class="card"><div class="stat-label">{dot}{html.escape(label)}</div>'
        f'<div class="stat-value{size}">{value}</div>{foot_html}</div>'
    )


def stat_row(cards: list[str]) -> None:
    for col, card in zip(st.columns(len(cards)), cards):
        col.markdown(card, unsafe_allow_html=True)


def change_chip(pct: float | None, lower_is_good: bool = True) -> str:
    if pct is None or pd.isna(pct):
        return '<span class="chip neutral">No comparison yet</span>'
    up = pct >= 0
    cls = ("up" if lower_is_good else "down") if up else ("down" if lower_is_good else "up")
    arrow = icon("trend_up" if up else "trend_down", 14, 2.2)
    return f'<span class="chip {cls}">{arrow}{abs(pct):.0f}%</span>'


def category_strip(totals: pd.Series) -> str:
    total = totals.sum() or 1
    bars = "".join(
        f'<span style="width:{v / total * 100:.2f}%;background:{cat_color(k)};animation-delay:{i * 80}ms"></span>'
        for i, (k, v) in enumerate(totals.items())
    )
    legend = "".join(
        f'<span><span class="dot" style="background:{cat_color(k)}"></span> {html.escape(k)}<b>{v / total * 100:.0f}%</b></span>'
        for k, v in totals.items()
    )
    return f'<div class="strip">{bars}</div><div class="legend">{legend}</div>'


def meters(totals: pd.Series) -> str:
    total = totals.sum() or 1
    peak = totals.max() or 1
    rows = []
    for i, (cat, amt) in enumerate(totals.items()):
        c = cat_color(cat)
        rows.append(
            f'<div class="meter-row">{cat_icon(cat, 36)}'
            f'<div><div class="meter-name">{html.escape(cat)}<span>{amt / total * 100:.0f}%</span></div>'
            f'<div class="meter"><i style="width:{amt / peak * 100:.1f}%;background:{c};animation-delay:{i * 70}ms"></i></div></div>'
            f'<div class="meter-amt">{money(amt)}</div></div>'
        )
    return '<div class="card">' + "".join(rows) + "</div>"


def transaction_list(df: pd.DataFrame) -> str:
    if df.empty:
        return '<div class="card muted">No transactions yet. Add your first expense to get started.</div>'
    today = pd.Timestamp.today().normalize()
    parts = ['<div class="card" style="padding:8px 18px 10px">']
    for day, group in df.sort_values(["date", "row"], ascending=False).groupby(df["date"].dt.normalize(), sort=False):
        if pd.isna(day):
            label = "Undated"
        elif day == today:
            label = "Today"
        elif day == today - pd.Timedelta(days=1):
            label = "Yesterday"
        else:
            label = day.strftime("%A, %d %B %Y" if day.year != today.year else "%A, %d %B")
        parts.append(f'<div class="tx-group">{label}</div>')
        for _, r in group.iterrows():
            title = html.escape(r["description"] or r["category"])
            parts.append(
                f'<div class="tx">{cat_icon(r["category"], 38)}'
                f'<div class="tx-main"><div class="tx-title">{title}</div>'
                f'<div class="tx-meta">{html.escape(r["category"])} · {html.escape(str(r["payment_method"]))}</div></div>'
                f'<div class="tx-amt">−{money(r["amount"], 2)}</div></div>'
            )
    parts.append("</div>")
    return "".join(parts)


def insight_tile(icon_name: str, color: str, title: str, body: str) -> str:
    return (
        f'<div class="card insight"><div class="insight-icon" style="background:{color}1f;color:{color}">'
        f'{icon(icon_name, 20)}</div><div><div class="insight-title">{title}</div>'
        f'<div class="insight-body">{body}</div></div></div>'
    )


def ring(fraction: float, color: str, size: int = 132, stroke: int = 12) -> str:
    fraction = max(0.0, min(1.0, fraction))
    r = (size - stroke) / 2
    circ = 2 * 3.14159265 * r
    return (
        f'<svg class="ring" width="{size}" height="{size}" viewBox="0 0 {size} {size}" style="transform:rotate(-90deg)">'
        f'<circle cx="{size/2}" cy="{size/2}" r="{r}" fill="none" stroke="var(--hairline)" stroke-width="{stroke}"/>'
        f'<circle cx="{size/2}" cy="{size/2}" r="{r}" fill="none" stroke="{color}" stroke-width="{stroke}" '
        f'stroke-linecap="round" stroke-dasharray="{circ:.1f}" stroke-dashoffset="{circ * (1 - fraction):.1f}"/></svg>'
    )


def greeting() -> str:
    h = datetime.now().hour
    return "Good morning" if h < 12 else "Good afternoon" if h < 17 else "Good evening"


# -------------------------------------------------------------------- charts

def style_fig(fig: go.Figure, height: int = 340) -> go.Figure:
    t = tokens()
    fig.update_layout(
        height=height,
        margin=dict(l=4, r=4, t=10, b=4),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="-apple-system, BlinkMacSystemFont, 'SF Pro Text', Inter, sans-serif", color=t["text2"], size=12),
        hoverlabel=dict(bgcolor=t["elevated"], bordercolor=t["hairline"], font=dict(color=t["text"], size=13)),
        showlegend=False,
        transition=dict(duration=500, easing="cubic-in-out"),
    )
    fig.update_xaxes(showgrid=False, zeroline=False, linecolor=t["hairline"], tickfont=dict(color=t["text2"]))
    fig.update_yaxes(gridcolor=t["grid"], zeroline=False, showline=False, tickprefix="₹", tickfont=dict(color=t["text3"]))
    return fig


def chart(fig: go.Figure, key: str | None = None) -> None:
    st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False}, key=key)


def monthly_totals(df: pd.DataFrame) -> pd.Series:
    if df.empty:
        return pd.Series(dtype=float)
    s = df.dropna(subset=["date"]).groupby(df["date"].dt.to_period("M"))["amount"].sum().sort_index()
    if s.empty:
        return s
    full = pd.period_range(s.index.min(), s.index.max(), freq="M")
    return s.reindex(full, fill_value=0.0)


def area_chart(months: pd.Series, forecast: float | None = None, height: int = 320) -> go.Figure:
    t = tokens()
    accent = t["accent"]
    x = [p.to_timestamp() for p in months.index]
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=x, y=months.values, mode="lines+markers", line=dict(color=accent, width=3, shape="linear"),
        marker=dict(size=7, color=t["surface_solid"], line=dict(color=accent, width=2.5)),
        fill="tozeroy", fillcolor=_alpha(accent, 0.12),
        hovertemplate="%{x|%B %Y}<br><b>₹%{y:,.0f}</b><extra></extra>", name="Actual",
    ))
    if forecast is not None and len(x):
        nxt = (months.index[-1] + 1).to_timestamp()
        fig.add_trace(go.Scatter(
            x=[x[-1], nxt], y=[months.values[-1], forecast], mode="lines+markers",
            line=dict(color=accent, width=3, dash="dot"),
            marker=dict(size=[0, 12], color=accent, line=dict(color=t["surface_solid"], width=3)),
            hovertemplate="%{x|%B %Y} · forecast<br><b>₹%{y:,.0f}</b><extra></extra>", name="Forecast",
        ))
        fig.add_vrect(x0=x[-1], x1=nxt, fillcolor=_alpha(accent, 0.05), line_width=0)
    fig = style_fig(fig, height)
    fig.update_xaxes(tickformat="%b %y", dtick="M1" if len(x) <= 14 else "M2")
    return fig


def donut(totals: pd.Series, height: int = 320) -> go.Figure:
    t = tokens()
    fig = go.Figure(go.Pie(
        labels=totals.index, values=totals.values, hole=0.72, sort=False, direction="clockwise",
        marker=dict(colors=[cat_color(c) for c in totals.index], line=dict(color=t["surface_solid"], width=3)),
        textinfo="none", hovertemplate="%{label}<br><b>₹%{value:,.0f}</b> · %{percent}<extra></extra>",
    ))
    fig.add_annotation(text=f"<b>{money(totals.sum())}</b>", showarrow=False, y=0.54,
                       font=dict(size=24, color=t["text"]))
    fig.add_annotation(text="total", showarrow=False, y=0.42, font=dict(size=13, color=t["text2"]))
    return style_fig(fig, height)


def _alpha(hex_color: str, a: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{a})"


def setup() -> pd.DataFrame:
    """Call at the top of every page: theme + CSS + fresh data."""
    theme_name()
    inject_css()
    return load_expenses()
