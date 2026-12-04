import streamlit as st

from login import require_login

st.set_page_config(
    page_title="Listing content optimizer",
    page_icon="media/logo.ico",
    layout="wide",
    initial_sidebar_state="collapsed",
)

require_login()

st.title("AI powered Title and Bulletpoints optimizer")
st.warning(
    "This page is parked for now. It relied on the OpenAI Assistants API, "
    "which OpenAI has shut down."
)
