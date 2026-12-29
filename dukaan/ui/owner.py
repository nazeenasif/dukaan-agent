"""Shop owner dashboard, protected by OWNER_PIN from .env or Streamlit secrets.

Rule 3: orders above Rs 10,000 wait here until the owner approves or rejects them.
Customer names can come from the chat, so they are escaped before going into HTML.
"""

import hmac

import streamlit as st

from dukaan.config import get_setting
from dukaan.db import open_database
from dukaan.orders import (MAX_RESTOCK, OrderError, approve_order, list_orders, list_products,
                           reject_order, restock, sales_summary)
from dukaan.shop import SHOP_NAME, UTC_OFFSET_HOURS
from dukaan.ui.catalog import look
from dukaan.ui.style import badge, banner, esc, html, money, receipt, status_badge, stock_bar, table

MAX_PIN_TRIES = 5
LOW_STOCK = 10


def owner_page():
    banner(SHOP_NAME, "Owner dashboard", "Approve large orders, follow today's sales and watch stock.")
    pin = get_setting("OWNER_PIN")
    if not pin:
        st.error("Set OWNER_PIN in .env or Streamlit secrets to use this page (see .env.example).")
        st.stop()

    if not st.session_state.get("owner_ok"):
        _login(pin)
        return

    conn = open_database()
    if flash := st.session_state.pop("owner_flash", None):   # (ok, message) from the last action
        ok, message = flash
        (st.success if ok else st.error)(message)

    pending = list_orders(conn, "pending_approval")
    orders = list_orders(conn)
    products = list_products(conn)
    low = [p for p in products if p["stock"] < LOW_STOCK]
    today = sales_summary(conn, UTC_OFFSET_HOURS)

    # Two tiles per row: wide enough for values like "Rs 124,140" (fixed narrow tiles cut them off).
    # On a phone the columns stack, one tile per row.
    top_left, top_right = st.columns(2)
    top_left.metric("Today's sales", money(today["revenue"]))
    top_right.metric("Orders today", today["orders"])
    bottom_left, bottom_right = st.columns(2)
    bottom_left.metric("Average order", money(today["average"]))
    bottom_right.metric("Awaiting approval", len(pending))
    if today["best_seller"]:
        st.caption(f"⭐ Best seller today: **{today['best_seller']}**")

    pending_tab, orders_tab, stock_tab = st.tabs(
        [f"Pending ({len(pending)})", "All orders", f"Stock ({len(low)} low)"])
    with pending_tab:
        _pending_orders(conn, pending)
    with orders_tab:
        _all_orders(orders)
    with stock_tab:
        _restock_form(conn, products)
        _stock(products)

    st.divider()
    if st.button("Log out", icon=":material/logout:", key="logout", type="tertiary"):
        st.session_state.owner_ok = False
        st.rerun()


def _login(pin):
    tries = st.session_state.get("pin_tries", 0)
    if tries >= MAX_PIN_TRIES:
        st.error("Too many wrong PINs. Please try again later.")
        return
    with st.form("login"):
        st.markdown("#### Owner sign in")
        st.caption("Enter the owner PIN to manage orders and stock.")
        entered = st.text_input("Owner PIN", type="password", key="pin", label_visibility="collapsed",
                                placeholder="PIN")
        if st.form_submit_button("Sign in", icon=":material/lock_open:", type="primary",
                                 width="stretch", key="login_btn"):
            # compare_digest takes the same time whether the PIN is close or not
            if hmac.compare_digest(entered.encode(), pin.encode()):
                st.session_state.owner_ok = True
                st.session_state.pin_tries = 0
                st.rerun()
            else:
                st.session_state.pin_tries = tries + 1
                if st.session_state.pin_tries >= MAX_PIN_TRIES:
                    st.rerun()   # show the locked message straight away
                st.error(f"Wrong PIN ({MAX_PIN_TRIES - tries - 1} tries left)")


def _pending_orders(conn, pending):
    if not pending:
        st.info("No orders are waiting for approval.", icon=":material/task_alt:")
        return
    for order in pending:
        who = esc(order["customer_name"] or "Customer")
        html(f"<div class='dk-label'>{who} · {status_badge(order['status'])}</div>"
             + receipt(SHOP_NAME, order, "Waiting for your approval"))
        approve_col, reject_col = st.columns(2)
        if approve_col.button("Approve", icon=":material/check:", type="primary", width="stretch",
                              key=f"approve-{order['order_id']}"):
            _act(conn, approve_order, order["order_id"], "approved")
        if reject_col.button("Reject", icon=":material/close:", width="stretch",
                             key=f"reject-{order['order_id']}"):
            _act(conn, reject_order, order["order_id"], "rejected, stock restored")


def _act(conn, action, order_id, done):
    try:
        action(conn, order_id)
        st.session_state.owner_flash = (True, f"Order #{order_id} {done}.")
    except OrderError as error:   # e.g. already handled in another tab
        st.session_state.owner_flash = (False, str(error))
    st.rerun()


# Plain HTML tables and CSS bars: st.dataframe and charts need numpy, which this PC's
# Windows policy blocks, and simple tables also read well on a phone.

def _all_orders(orders):
    if not orders:
        st.info("No orders yet.", icon=":material/inbox:")
        return
    html(table(
        ["#", "Status", "Customer", "Total"],
        [(f"{o['order_id']}<br><span class='dk-muted'>{esc(o['created_at'][5:16])}</span>",
          status_badge(o["status"]), esc(o["customer_name"] or "-"), money(o["total"]))
         for o in orders],
        right_align=(3,),
    ))


def _restock_form(conn, products):
    """Add a delivery to stock. The lowest-stock product is selected first."""
    by_stock = sorted(products, key=lambda p: p["stock"])
    names = {p["id"]: f"{look(p['name'])[0]} {p['name']} ({p['unit']}) · {p['stock']} in stock"
             for p in by_stock}
    with st.form("restock", border=True):
        st.markdown("**Restock**")
        product_col, qty_col = st.columns([3, 1])
        product_id = product_col.selectbox("Product", list(names), format_func=names.get,
                                           key="restock_product")
        quantity = qty_col.number_input("Quantity", min_value=1, max_value=MAX_RESTOCK, value=10,
                                        step=1, key="restock_qty")
        if st.form_submit_button("Add stock", icon=":material/inventory_2:", type="primary",
                                 width="stretch", key="restock_btn"):
            try:
                product = restock(conn, product_id, int(quantity))
                st.session_state.owner_flash = (True, f"Added {int(quantity)} × {product['name']}. "
                                                      f"Stock is now {product['stock']}.")
            except OrderError as error:
                st.session_state.owner_flash = (False, f"Could not restock: {error}")
            st.rerun()


def _stock(products):
    scale = max((p["stock"] for p in products), default=0)
    html(table(
        ["Product", "Price", "Stock", ""],
        [(f"{look(p['name'])[0]} {esc(p['name'])}<br><span class='dk-muted'>{esc(p['unit'])}</span>",
          money(p["price"]),
          stock_bar(p["stock"], scale),
          f"{p['stock']} {badge('Low', 'dk-low')}" if p["stock"] < LOW_STOCK else str(p["stock"]))
         for p in sorted(products, key=lambda p: p["stock"])],   # lowest stock first
        right_align=(1, 3),
    ))
