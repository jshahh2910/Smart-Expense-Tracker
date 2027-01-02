"""Entry point: `streamlit run overview.py`."""

import streamlit as st
from streamlit.errors import FragmentHandledException

import auth
import ui

st.set_page_config(page_title="Ledger · Smart Expense Tracker", page_icon=ui.FAVICON, layout="wide")

# Nothing below runs until someone is signed in: this shows the sign-in page and stops otherwise.
auth.require_user()

# Navigation lives in the bar at the top (ui.nav), so Streamlit's own is hidden.
nav = st.navigation(
    [st.Page(path, title=title, icon=icon, default=(title == "Overview")) for path, title, icon in ui.NAV]
    + [st.Page("views/privacy.py", title="Privacy", icon=":material/shield:")],     # from the account menu
    position="hidden",
)
st.session_state["_page"] = nav.title
try:
    nav.run()
except FragmentHandledException:
    raise                       # a dialog's own error, already shown by Streamlit
except Exception as exc:        # st.rerun and st.stop are BaseExceptions, so they pass straight through
    ui.error_screen(exc)
