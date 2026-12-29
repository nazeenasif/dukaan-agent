"""Customer page: browse the shop, chat with the assistant, check and confirm the order.

Rule 1: the receipt shows prices and totals read from the database.
Rule 2: Confirm, Cancel and "Add" call code directly (handle_confirm, handle_cancel,
        add_item); the model is never asked to place or cancel an order.
"""

import json

import streamlit as st

from dukaan.agent import Agent, make_client
from dukaan.chat import add_item, approval_updates, handle_cancel, handle_confirm
from dukaan.db import open_database
from dukaan.orders import APPROVAL_LIMIT, get_order_status, list_products
from dukaan.shop import HELPER_NAME, SHOP_NAME, TAGLINE
from dukaan.ui.catalog import CATEGORIES, look
from dukaan.ui.style import banner, esc, html, money, progress_steps, receipt, status_badge, stock_badge

MAX_MESSAGES = 20   # customer messages per browser session
APPROVAL_CHECK_SECONDS = 5   # how often a waiting customer's page checks for the owner's decision

AVATARS = {"user": "🙂", "assistant": "🧑‍🌾"}
SUGGESTIONS = [
    "2 kg rice and a dozen eggs",
    "Do you have milk and yogurt?",
    "I need 1 litre of cooking oil",
]
TOOL_LABELS = {
    "search_products": "Searched the shelves",
    "check_stock": "Checked stock",
    "create_order": "Prepared a draft order",
    "get_order_status": "Looked up an order",
}
WELCOME = (f"Hi, I'm {HELPER_NAME} 👋 Tell me what you need and I'll put your order together. "
           "You can also tap **Add** on any product above.")


def customer_page():
    conn = open_database()
    try:
        agent = _get_agent(conn)
    except RuntimeError as error:   # .env / secrets missing OPENROUTER_API_KEY or MODEL_NAME
        st.error(str(error))
        st.stop()

    _post_approval_updates(agent, conn)
    _celebrate_if_due()
    _banner(conn, agent)
    _shop_grid(conn, agent)

    prompt = None
    if not st.session_state.chat:
        prompt = _welcome()
    for message in st.session_state.chat:
        _show_message(message)

    _order_summary(conn, agent)
    _last_order_progress(conn, agent)

    messages_left = MAX_MESSAGES - st.session_state.sent
    if messages_left <= 0:
        st.info(f"You've reached the limit of {MAX_MESSAGES} messages for this chat.",
                icon=":material/block:")
    typed = st.chat_input(f"Message {HELPER_NAME}… e.g. 2 kg rice and 6 eggs",
                          disabled=messages_left <= 0, key="prompt")
    st.caption(f"{max(messages_left, 0)} of {MAX_MESSAGES} messages left")
    prompt = typed or prompt

    if prompt and messages_left > 0:
        st.session_state.sent += 1
        st.session_state.browsing = False
        user_message = {"role": "user", "content": prompt}
        st.session_state.chat.append(user_message)
        _show_message(user_message)   # show it right away, before the model answers
        reply, tools = _answer_with_live_steps(agent, conn, prompt)
        st.session_state.chat.append({"role": "assistant", "content": reply, "tools": tools})
        st.rerun()


def _get_agent(conn):
    """One Agent per browser session, kept in st.session_state."""
    st.session_state.setdefault("chat", [])         # what we display: {"role", "content", "tools"}
    st.session_state.setdefault("sent", 0)          # customer messages sent so far
    st.session_state.setdefault("browsing", False)  # keep the shop grid open after an "Add"
    if "agent" not in st.session_state:
        client, model = make_client()
        st.session_state.agent = Agent(conn, client, model)
    agent = st.session_state.agent
    # Streamlit can run each rerun on a different thread, and a SQLite connection
    # must stay on the thread that opened it, so give the agent this run's connection.
    agent.conn = conn
    return agent


# ---------- top of the page ----------

def _banner(conn, agent):
    pill = "🧺 Your basket is empty"
    if agent.draft_order_id is not None:
        order = get_order_status(conn, agent.draft_order_id)
        if order["status"] == "draft":
            count = sum(item["quantity"] for item in order["items"])
            pill = f"🧺 {count} item{'s' if count != 1 else ''} · {money(order['total'])}"
    banner(SHOP_NAME, "What can we get you today?", TAGLINE, pill)


def _shop_grid(conn, agent):
    expanded = not st.session_state.chat or st.session_state.browsing
    with st.expander("Browse the shop", icon=":material/storefront:", expanded=expanded):
        category = st.pills("Category", CATEGORIES, default="All", key="category",
                            label_visibility="collapsed") or "All"
        products = [p for p in list_products(conn) if category == "All" or look(p["name"])[1] == category]
        with st.container(horizontal=True, wrap=True, gap="small"):
            for p in products:
                emoji, _ = look(p["name"])
                with st.container(border=True, key=f"card-{p['id']}", width=168):
                    html(f"<div class='dk-prod'><div class='emoji'>{emoji}</div>"
                         f"<div class='name'>{esc(p['name'])}</div><div class='unit'>{esc(p['unit'])}</div>"
                         f"<div class='price'>{money(p['price'])}</div>{stock_badge(p['stock'])}</div>")
                    if st.button("Add", icon=":material/add_shopping_cart:", key=f"add-{p['id']}",
                                 width="stretch", disabled=p["stock"] == 0):
                        st.session_state.browsing = True
                        text = add_item(agent, conn, p["id"])
                        st.toast(text, icon="🧺")
                        _button_reply(text)


def _welcome():
    """First visit: a greeting and example orders. Returns a suggestion if one was tapped."""
    with st.chat_message("assistant", avatar=AVATARS["assistant"]):
        st.markdown(WELCOME)
        html("<div class='dk-label'>Try an example</div>")
        chosen = None
        with st.container(horizontal=True, wrap=True):
            for i, text in enumerate(SUGGESTIONS):
                if st.button(text, key=f"suggestion-{i}", type="secondary"):
                    chosen = text
    return chosen


# ---------- the conversation ----------

def _answer_with_live_steps(agent, conn, prompt):
    command = prompt.strip().lower()
    if command == "/confirm":
        return _confirm(agent, conn), []
    if command == "/cancel":
        return handle_cancel(agent, conn), []

    with st.status(f"{HELPER_NAME} is working on it…", expanded=True) as status:
        def show_step(name, arguments, result):   # called by the agent after each tool
            status.write(_step_text(name, result))
        agent.on_tool_call = show_step
        try:
            reply = agent.chat(prompt)
        finally:
            agent.on_tool_call = None
        steps = len(agent.last_tool_calls)
        status.update(label=f"Done · {steps} step{'s' if steps != 1 else ''}", state="complete",
                      expanded=False)
    return reply, agent.last_tool_calls


def _step_text(name, result):
    """A one-line, human summary of a tool call, for the live progress box."""
    if "error" in result:
        return f"⚠️ {TOOL_LABELS.get(name, name)}: {result['error']}"
    data = result["result"]
    if name == "search_products":
        found = [f"{query} → {matches[0]['name'] if matches else 'not sold here'}"
                 for query, matches in data.items()]
        return "✓ Searched: " + ", ".join(found)
    if name == "check_stock":
        return f"✓ Stock: {data['name']}, {data['available']} available"
    if name == "create_order":
        return f"✓ Draft order #{data['order_id']} ready · {money(data['total'])}"
    if name == "get_order_status":
        return f"✓ Order #{data['order_id']} is {data['status'].replace('_', ' ')}"
    return f"✓ {name}"


def _show_message(message):
    with st.chat_message(message["role"], avatar=AVATARS[message["role"]]):
        st.markdown(message["content"])
        if message.get("tools"):
            _show_tools(message["tools"])


def _show_tools(tools):
    label = f"Agent activity · {len(tools)} step{'s' if len(tools) != 1 else ''}"
    with st.expander(label, icon=":material/manage_search:"):
        for number, tool in enumerate(tools, 1):
            st.markdown(f"**{number}.** {_step_text(tool['name'], tool['result'])}")
            st.code(_pretty_json(tool["arguments"]), language="json")
            st.json(tool["result"], expanded=False)


def _pretty_json(text):
    try:
        return json.dumps(json.loads(text), indent=2, ensure_ascii=False)
    except (json.JSONDecodeError, TypeError):
        return str(text)   # the model sent invalid JSON: show it as it was


# ---------- the order ----------

def _order_summary(conn, agent):
    if agent.draft_order_id is None:
        return
    order = get_order_status(conn, agent.draft_order_id)
    if order["status"] != "draft":
        agent.draft_order_id = None
        return

    needs_approval = order["total"] > APPROVAL_LIMIT
    html("<div class='dk-label'>Your order</div>" + progress_steps("draft", needs_approval)
         + receipt(SHOP_NAME, order, "Not placed yet · check your items, then confirm"))
    if needs_approval:
        st.caption(f"Orders above {money(APPROVAL_LIMIT)} are approved by the shop owner after you confirm.")

    confirm_col, cancel_col = st.columns(2)
    if confirm_col.button("Confirm order", icon=":material/check:", type="primary", width="stretch",
                          key=f"confirm-{order['order_id']}"):
        _button_reply(_confirm(agent, conn))
    if cancel_col.button("Cancel", icon=":material/close:", width="stretch",
                         key=f"cancel-{order['order_id']}"):
        _button_reply(handle_cancel(agent, conn))


def _confirm(agent, conn):
    """Place the draft and remember it, so its progress stays on screen."""
    order_id = agent.draft_order_id
    text = handle_confirm(agent, conn)
    if order_id is not None:
        status = get_order_status(conn, order_id)["status"]
        if status in ("confirmed", "pending_approval"):
            st.session_state.last_order_id = order_id
        if status == "confirmed":
            st.session_state.celebrate = True
    return text


def _last_order_progress(conn, agent):
    order_id = st.session_state.get("last_order_id")
    if order_id is None or agent.draft_order_id is not None:
        return
    order = get_order_status(conn, order_id)
    html(f"<div class='dk-label'>Order #{order_id} · {status_badge(order['status'])}</div>"
         + progress_steps(order["status"], order["total"] > APPROVAL_LIMIT))
    if agent.awaiting_approval:
        # A fragment re-runs on its own timer, so the page notices the owner's decision
        # without the customer clicking anything.
        st.fragment(_approval_watcher, run_every=APPROVAL_CHECK_SECONDS)()


def _post_approval_updates(agent, conn):
    """Add the owner's decisions to the chat. Returns True if there was news."""
    waiting = list(agent.awaiting_approval)
    updates = approval_updates(agent, conn)
    for text in updates:
        st.session_state.chat.append({"role": "assistant", "content": text})
    if any(get_order_status(conn, order_id)["status"] == "confirmed"
           for order_id in waiting if order_id not in agent.awaiting_approval):
        st.session_state.celebrate = True
    return bool(updates)


def _approval_watcher():
    agent = st.session_state.agent
    agent.conn = open_database()   # this timer may run on its own thread
    waiting = ", ".join(f"#{order_id}" for order_id in agent.awaiting_approval)
    st.info(f"Waiting for the shop owner to approve order {waiting}. This page updates by itself.",
            icon=":material/hourglass_top:")
    if _post_approval_updates(agent, agent.conn):
        st.rerun(scope="app")   # redraw the whole page so the new message shows in the chat


def _celebrate_if_due():
    if st.session_state.pop("celebrate", False):
        st.balloons()
        st.toast("Order placed. Thank you for shopping with us!", icon="🎉")


def _button_reply(text):
    st.session_state.chat.append({"role": "assistant", "content": text})
    st.rerun()
