"""Entry point: `streamlit run overview.py`."""

import streamlit as st

st.set_page_config(page_title="Ledger · Smart Expense Tracker", page_icon="◐", layout="wide")

nav = st.navigation(
    [
        st.Page("views/overview.py", title="Overview", icon=":material/space_dashboard:", default=True),
        st.Page("views/analytics.py", title="Analytics", icon=":material/donut_large:"),
        st.Page("views/forecast.py", title="Forecast", icon=":material/timeline:"),
        st.Page("views/insights.py", title="Insights", icon=":material/auto_awesome:"),
    ],
    position="top",
)
nav.run()
