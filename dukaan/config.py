"""Read settings (OPENROUTER_API_KEY, MODEL_NAME, OWNER_PIN) from one place.

Order:
1. Environment variables, including ones loaded from a local .env file (python-dotenv).
2. Streamlit secrets: .streamlit/secrets.toml locally, or the Secrets box on
   Streamlit Community Cloud.

Values are returned to the caller only; they are never printed or logged.
"""

import os

from dotenv import load_dotenv


def get_setting(name):
    load_dotenv()   # does nothing if there is no .env file
    return os.getenv(name) or _from_streamlit_secrets(name)


def _from_streamlit_secrets(name):
    try:
        import streamlit as st
        value = st.secrets.get(name)
    except FileNotFoundError:   # no secrets.toml and not on Streamlit Cloud
        return None
    return str(value) if value is not None else None   # a PIN like 1234 may come back as a number
