"""Terminal chat for DukaanAgent.

Run from the project root:  python -m dukaan.chat

/confirm and /cancel are handled HERE, not by the model (rule 2): they call
confirm_order / cancel_order directly. The Streamlit app reuses handle_confirm and handle_cancel.
The bill shown to the customer is printed from the database, not from the model's text (rule 1).
"""

import logging
from pathlib import Path

from dukaan.agent import Agent, make_client
from dukaan.db import open_database
from dukaan.orders import OrderError, cancel_order, confirm_order, create_order, get_order_status
from dukaan.seed import ensure_seeded

LOG_PATH = Path(__file__).resolve().parent.parent / "agent.log"

HELP = ("Type your order. /confirm places your draft order, "
        "/cancel cancels it, /quit exits.")


def format_order(order):
    """A bill built only from database values."""
    lines = [f"--- Draft order #{order['order_id']} ---"]
    for item in order["items"]:
        lines.append(f"{item['quantity']} x {item['name']} ({item['unit']}) @ Rs {item['unit_price']:,}"
                     f" = Rs {item['line_total']:,}")
    lines.append(f"Total: Rs {order['total']:,}")
    return "\n".join(lines)


def handle_confirm(agent, conn):
    """The customer typed /confirm: place the current draft. The model is not involved."""
    if agent.draft_order_id is None:
        return "There is no draft order yet. Tell me what you'd like to buy first."
    try:
        order = confirm_order(conn, agent.draft_order_id)
    except OrderError as error:
        return f"Could not place the order: {error}"

    agent.draft_order_id = None
    if order["status"] == "pending_approval":
        agent.awaiting_approval.append(order["order_id"])   # approval_updates() watches it
        text = (f"Order #{order['order_id']} received (Rs {order['total']:,}). Orders above Rs 10,000 "
                f"need the shop owner's approval, we'll let you know here as soon as they decide.")
    else:
        text = f"Order #{order['order_id']} placed! Total Rs {order['total']:,}. Thank you!"
    agent.add_note(text)   # so the model knows the order was placed
    return text


def handle_cancel(agent, conn):
    """The customer typed /cancel (or pressed Cancel): cancel the current draft."""
    if agent.draft_order_id is None:
        return "There is no draft order to cancel."
    try:
        order = cancel_order(conn, agent.draft_order_id)
    except OrderError as error:
        return f"Could not cancel the order: {error}"
    agent.draft_order_id = None
    text = f"Order #{order['order_id']} cancelled. Let me know if you need anything else."
    agent.add_note(text)
    return text


def add_item(agent, conn, product_id):
    """The customer tapped "+ Add" on a product card: one more unit in the draft.

    Done in code, not by the model: instant, no API request, and still only a DRAFT
    with database prices. The old draft is cancelled because the new one replaces it.
    """
    items, old_id = {}, agent.draft_order_id
    if old_id is not None:
        old = get_order_status(conn, old_id)
        if old["status"] == "draft":
            items = {item["product_id"]: item["quantity"] for item in old["items"]}
        else:
            old_id = None
    items[product_id] = items.get(product_id, 0) + 1
    try:
        order = create_order(conn, [{"product_id": p, "quantity": q} for p, q in items.items()])
    except OrderError as error:
        return f"Could not add that item: {error}"
    if old_id is not None:
        cancel_order(conn, old_id)
    agent.draft_order_id = order["order_id"]
    added = next(item for item in order["items"] if item["product_id"] == product_id)
    text = (f"Added 1 × {added['name']} ({added['unit']}). Draft order #{order['order_id']} "
            f"is now Rs {order['total']:,}.")
    agent.add_note(text)   # so the model knows what is in the draft
    return text


def approval_updates(agent, conn):
    """Messages for this customer's orders the owner has approved or rejected since we last looked.

    The owner works in a different session, so the customer side has to check the database.
    """
    messages = []
    for order_id in list(agent.awaiting_approval):
        order = get_order_status(conn, order_id)
        if order["status"] == "pending_approval":
            continue   # owner hasn't decided yet
        agent.awaiting_approval.remove(order_id)
        if order["status"] == "confirmed":
            text = (f"✅ Good news! The shop owner approved order #{order_id} (Rs {order['total']:,}). "
                    f"Your order is placed. Thank you!")
        else:
            text = (f"❌ Sorry, the shop owner did not approve order #{order_id} (Rs {order['total']:,}). "
                    f"It will not be delivered. Please contact the shop or place a smaller order.")
        agent.add_note(text)   # so the model knows the outcome too
        messages.append(text)
    return messages


def handle_line(agent, conn, line):
    """Process one line the customer typed and return what to print."""
    updates = approval_updates(agent, conn)   # news first, then the answer
    reply = _reply_to(agent, conn, line.strip())
    return "\n\n".join(updates + [reply])


def _reply_to(agent, conn, line):
    if line.lower() == "/confirm":
        return handle_confirm(agent, conn)
    if line.lower() == "/cancel":
        return handle_cancel(agent, conn)
    if line.lower() == "/help":
        return HELP

    draft_before = agent.draft_order_id
    reply = agent.chat(line)
    if agent.draft_order_id is not None and agent.draft_order_id != draft_before:
        bill = format_order(get_order_status(conn, agent.draft_order_id))
        reply += f"\n\n{bill}\nType /confirm to place this order."
    return reply


def main():
    logging.basicConfig(
        filename=LOG_PATH, level=logging.INFO, encoding="utf-8",
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        client, model = make_client()
    except RuntimeError as error:
        print(error)
        return

    conn = open_database()
    ensure_seeded(conn)

    agent = Agent(conn, client, model)
    print(f"DukaanAgent ({model}). {HELP}\nTool calls are logged to {LOG_PATH.name}.\n")
    while True:
        try:
            line = input("You: ")
        except (EOFError, KeyboardInterrupt):
            break
        if line.strip().lower() in ("/quit", "/exit"):
            break
        if line.strip():
            print(f"Dukaan: {handle_line(agent, conn, line)}\n")
    print("Goodbye!")
    conn.close()


if __name__ == "__main__":
    main()
