from dukaan.agent import Agent
from dukaan.chat import approval_updates, format_order, handle_line
from dukaan.orders import approve_order, get_order_status, reject_order
from tests.conftest import GHEE, RICE, stock_of
from tests.fake_model import FakeClient, call, text, tools


def make_agent(conn, *script):
    # A FakeClient with no script fails the test if the model is called at all
    return Agent(conn, FakeClient(*script), "test-model")


def order_turn(conn, items, reply="Draft ready"):
    """An agent whose model creates a draft with these items on the first message."""
    agent = make_agent(conn, tools(call("create_order", {"items": items})), text(reply))
    output = handle_line(agent, conn, "order please")
    return agent, output


def test_bill_is_printed_from_the_database(conn):
    # The model's text claims a wrong total; the printed bill uses the database
    agent, output = order_turn(conn, [{"product_id": RICE, "quantity": 2}], reply="The total is Rs 5")
    assert "2 x Basmati Rice (1 kg) @ Rs 450 = Rs 900" in output
    assert "Total: Rs 900" in output
    assert "/confirm" in output


def test_confirm_places_the_draft_without_calling_the_model(conn):
    agent, _ = order_turn(conn, [{"product_id": RICE, "quantity": 2}])
    order_id = agent.draft_order_id
    output = handle_line(agent, conn, "/confirm")   # script is empty now: model must not be called
    assert f"Order #{order_id} placed" in output
    assert get_order_status(conn, order_id)["status"] == "confirmed"
    assert stock_of(conn, RICE) == 48
    assert agent.draft_order_id is None
    assert agent.messages[-1] == {"role": "assistant", "content": output}   # model will know


def test_confirm_is_case_and_space_insensitive(conn):
    agent, _ = order_turn(conn, [{"product_id": RICE, "quantity": 1}])
    assert "placed" in handle_line(agent, conn, "  /CONFIRM ")


def test_big_order_waits_for_owner(conn):
    agent, _ = order_turn(conn, [{"product_id": GHEE, "quantity": 4}])   # Rs 10,400
    output = handle_line(agent, conn, "/confirm")
    assert "owner's approval" in output
    assert get_order_status(conn, 1)["status"] == "pending_approval"


def test_confirm_with_no_draft(conn):
    agent = make_agent(conn)
    assert "no draft order" in handle_line(agent, conn, "/confirm")


def test_confirm_twice_does_not_place_twice(conn):
    agent, _ = order_turn(conn, [{"product_id": RICE, "quantity": 1}])
    handle_line(agent, conn, "/confirm")
    assert "no draft order" in handle_line(agent, conn, "/confirm")
    assert stock_of(conn, RICE) == 49


def test_confirm_fails_cleanly_when_stock_ran_out(conn):
    agent, _ = order_turn(conn, [{"product_id": GHEE, "quantity": 5}])
    conn.execute("UPDATE products SET stock = 2 WHERE id = ?", (GHEE,))   # sold in the shop meanwhile
    output = handle_line(agent, conn, "/confirm")
    assert "Could not place the order" in output and "Only 2" in output
    assert agent.draft_order_id is not None                              # draft kept, can be changed
    assert get_order_status(conn, agent.draft_order_id)["status"] == "draft"


def test_typing_confirm_in_words_goes_to_the_model_not_confirm_order(conn):
    agent, _ = order_turn(conn, [{"product_id": RICE, "quantity": 1}])
    agent.client.script = [text("Type /confirm to place it.")]
    handle_line(agent, conn, "yes, confirm it")
    assert get_order_status(conn, agent.draft_order_id)["status"] == "draft"


def test_no_bill_when_no_new_draft(conn):
    agent = make_agent(conn, text("How many kg?"))
    assert handle_line(agent, conn, "rice") == "How many kg?"


def test_format_order(conn):
    agent, _ = order_turn(conn, [{"product_id": RICE, "quantity": 1}, {"product_id": GHEE, "quantity": 1}])
    bill = format_order(get_order_status(conn, agent.draft_order_id))
    assert bill.splitlines()[-1] == "Total: Rs 3,050"


def test_cancel_command_cancels_the_draft(conn):
    agent, _ = order_turn(conn, [{"product_id": RICE, "quantity": 1}])
    order_id = agent.draft_order_id
    output = handle_line(agent, conn, "/cancel")
    assert f"Order #{order_id} cancelled" in output
    assert get_order_status(conn, order_id)["status"] == "cancelled"
    assert agent.draft_order_id is None
    assert "no draft order" in handle_line(agent, conn, "/confirm")


def test_cancel_with_no_draft(conn):
    assert "no draft order to cancel" in handle_line(make_agent(conn), conn, "/cancel")


# ---------- telling the customer about the owner's decision ----------

def big_pending_order(conn):
    agent, _ = order_turn(conn, [{"product_id": GHEE, "quantity": 4}])   # Rs 10,400
    handle_line(agent, conn, "/confirm")
    return agent


def test_pending_order_is_watched(conn):
    agent = big_pending_order(conn)
    assert agent.awaiting_approval == [1]
    assert approval_updates(agent, conn) == []   # owner hasn't decided yet
    assert agent.awaiting_approval == [1]


def test_small_order_is_not_watched(conn):
    agent, _ = order_turn(conn, [{"product_id": RICE, "quantity": 1}])
    handle_line(agent, conn, "/confirm")
    assert agent.awaiting_approval == []


def test_customer_is_told_when_owner_approves(conn):
    agent = big_pending_order(conn)
    approve_order(conn, 1)
    updates = approval_updates(agent, conn)
    assert len(updates) == 1
    assert "approved order #1 (Rs 10,400)" in updates[0] and "placed" in updates[0]
    assert agent.messages[-1] == {"role": "assistant", "content": updates[0]}   # model knows too
    assert agent.awaiting_approval == []
    assert approval_updates(agent, conn) == []   # told only once


def test_customer_is_told_when_owner_rejects(conn):
    agent = big_pending_order(conn)
    reject_order(conn, 1)
    updates = approval_updates(agent, conn)
    assert "did not approve order #1" in updates[0]


def test_terminal_chat_shows_the_news_before_the_next_reply(conn):
    agent = big_pending_order(conn)
    approve_order(conn, 1)
    agent.client.script = [text("Anything else?")]
    output = handle_line(agent, conn, "okay")
    assert output.index("approved order #1") < output.index("Anything else?")


# ---------- "Add" button on a product card ----------

def test_add_item_starts_and_grows_a_draft_without_the_model(conn):
    from dukaan.chat import add_item
    from dukaan.orders import list_orders
    agent = make_agent(conn)   # empty script: the model must not be called
    add_item(agent, conn, RICE)
    first = agent.draft_order_id
    text_out = add_item(agent, conn, RICE)
    order = get_order_status(conn, agent.draft_order_id)
    assert order["items"][0]["quantity"] == 2 and order["total"] == 900
    assert "Added 1 × Basmati Rice" in text_out
    assert get_order_status(conn, first)["status"] == "cancelled"   # replaced draft
    assert [o["status"] for o in list_orders(conn)].count("draft") == 1
    assert agent.messages[-1]["content"] == text_out                  # model knows


def test_add_item_respects_stock(conn):
    from dukaan.chat import add_item
    agent = make_agent(conn)
    from tests.conftest import SALT
    assert "Could not add" in add_item(agent, conn, SALT)   # out of stock
    assert agent.draft_order_id is None


def test_add_item_after_order_was_placed_starts_fresh(conn):
    from dukaan.chat import add_item
    agent, _ = order_turn(conn, [{"product_id": RICE, "quantity": 1}])
    handle_line(agent, conn, "/confirm")
    add_item(agent, conn, GHEE)
    order = get_order_status(conn, agent.draft_order_id)
    assert [i["name"] for i in order["items"]] == ["Ghee"]
