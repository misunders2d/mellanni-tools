import streamlit as st

from login import require_login

st.set_page_config(
    page_title="Price tracker",
    page_icon="media/logo.ico",
    layout="wide",
    initial_sidebar_state="collapsed",
)

require_login()

st.title("Price History")
st.warning(
    "This page is parked for now. It will be reworked to present Keepa tools "
    "for Amazon research."
)
