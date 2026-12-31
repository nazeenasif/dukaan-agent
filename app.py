"""DukaanAgent web app.  Run:  streamlit run app.py

Two pages: the customer chat and the shop owner's page.
The database is created and seeded automatically if it is missing.
"""

import logging
import os

import streamlit as st

from dukaan.chat import LOG_PATH
from dukaan.db import open_database
from dukaan.orders import list_orders
from dukaan.seed import ensure_seeded
from dukaan.shop import AUTHOR_NAME, COPYRIGHT_YEAR, SHOP_NAME
from dukaan.ui.customer import customer_page
from dukaan.ui.owner import owner_page
from dukaan.ui.style import CSS, footer, watermark

st.set_page_config(page_title=f"{SHOP_NAME} · Order groceries", page_icon="🧺", layout="centered")

st.markdown(CSS, unsafe_allow_html=True)   # shared look, see dukaan/ui/style.py
st.markdown(watermark(AUTHOR_NAME, COPYRIGHT_YEAR), unsafe_allow_html=True)   # © on every page


def setup_logging():
    """Tool calls go to agent.log, like the terminal chat. Added once per server process.
    DUKAAN_LOG lets tests write somewhere else."""
    log = logging.getLogger("dukaan")
    if not log.handlers:
        handler = logging.FileHandler(os.getenv("DUKAAN_LOG") or LOG_PATH, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        log.addHandler(handler)
        log.setLevel(logging.INFO)


setup_logging()
conn = open_database()   # creates the tables if missing
ensure_seeded(conn)      # adds the 20 products if the table is empty
pending = len(list_orders(conn, "pending_approval"))   # shown on the Owner tab
conn.close()

page = st.navigation(
    [
        st.Page(customer_page, title="Order", icon=":material/shopping_bag:", url_path="order", default=True),
        st.Page(owner_page, title=f"Owner ({pending})" if pending else "Owner",
                icon=":material/admin_panel_settings:", url_path="owner"),
    ],
    position="top",
)
page.run()
st.markdown(footer(AUTHOR_NAME, COPYRIGHT_YEAR), unsafe_allow_html=True)
