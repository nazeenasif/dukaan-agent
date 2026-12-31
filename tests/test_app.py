"""Streamlit pages tested with AppTest: a headless run of the real page code.

The model is the FakeClient, the database is the temporary test database,
and the real .env is never loaded.
"""

import re

import pytest
from streamlit.testing.v1 import AppTest

from dukaan.orders import approve_order, confirm_order, create_order, get_order_status, reject_order
from dukaan.ui import customer as customer_module
from dukaan.ui import owner as owner_module
from tests.conftest import GHEE, RICE, stock_of
from tests.fake_model import FakeClient, call, text, tools

PIN = "4321"


def customer_script():
    from dukaan.ui.customer import customer_page
    customer_page()


def owner_script():
    from dukaan.ui.owner import owner_page
    owner_page()


@pytest.fixture
def app_env(conn, tmp_path, monkeypatch):
    """Point the pages at the test database and a fake model; never read .env."""
    monkeypatch.setenv("DUKAAN_DB", str(tmp_path / "test.db"))   # same file as the conn fixture
    monkeypatch.setenv("OWNER_PIN", PIN)
    return monkeypatch


def with_model(app_env, *script):
    client = FakeClient(*script)
    app_env.setattr(customer_module, "make_client", lambda: (client, "test-model"))
    return client


def run(script):
    at = AppTest.from_function(script, default_timeout=10)
    at.run()
    assert not at.exception, at.exception
    return at


def all_markdown(at):
    return "\n".join(m.value for m in at.markdown)


def page_text(at):
    """What a person reads: the markdown with HTML tags removed and spaces tidied."""
    return " ".join(re.sub(r"<[^>]+>", " ", all_markdown(at)).split())


# ---------- whole app ----------

@pytest.fixture
def remove_log_handlers():
    """app.py adds a file handler to the 'dukaan' logger; take it off after the test
    so later tests don't write to a log file."""
    yield
    import logging
    log = logging.getLogger("dukaan")
    for handler in list(log.handlers):
        log.removeHandler(handler)
        handler.close()


def test_app_creates_and_seeds_a_missing_database(tmp_path, monkeypatch, remove_log_handlers):
    db_file = tmp_path / "brand_new.db"
    monkeypatch.setenv("DUKAAN_DB", str(db_file))
    monkeypatch.setenv("DUKAAN_LOG", str(tmp_path / "test.log"))   # never the real agent.log
    monkeypatch.setattr(customer_module, "make_client", lambda: (FakeClient(), "test-model"))
    at = AppTest.from_file("../app.py", default_timeout=10)
    at.run()
    assert not at.exception, at.exception
    from dukaan.db import get_connection
    assert get_connection(db_file).execute("SELECT COUNT(*) FROM products").fetchone()[0] == 20


# ---------- customer page ----------

def test_customer_page_loads(conn, app_env):
    with_model(app_env)
    at = run(customer_script)
    assert "Fresh Basket Grocery What can we get you today?" in page_text(at)
    assert not at.chat_input[0].disabled
    assert "20 of 20 messages left" in at.caption[-1].value


def test_missing_env_settings_show_an_error(conn, app_env):
    def no_settings():
        raise RuntimeError("Set OPENROUTER_API_KEY and MODEL_NAME in .env (see .env.example).")
    app_env.setattr(customer_module, "make_client", no_settings)
    at = run(customer_script)
    assert ".env" in at.error[0].value


def test_chat_shows_reply_draft_card_and_tool_calls(conn, app_env):
    with_model(app_env,
               tools(call("create_order", {"items": [{"product_id": RICE, "quantity": 2}]})),
               text("Your draft is ready!"))
    at = run(customer_script)
    at.chat_input[0].set_value("2 kg rice").run()
    assert not at.exception

    assert [m.name for m in at.chat_message] == ["user", "assistant"]
    shown = page_text(at)
    assert "Your draft is ready!" in shown
    assert "2 × Basmati Rice 1 kg @ Rs 450 Rs 900" in shown   # from the database
    assert "Total Rs 900" in shown
    assert "Agent activity · 1 step" in [e.label for e in at.expander]
    assert at.button(key="confirm-1") and at.button(key="cancel-1")
    assert "19 of 20 messages left" in at.caption[-1].value


def test_confirm_button_places_the_order(conn, app_env):
    with_model(app_env,
               tools(call("create_order", {"items": [{"product_id": RICE, "quantity": 2}]})),
               text("ok"))
    at = run(customer_script)
    at.chat_input[0].set_value("2 kg rice").run()
    at.button(key="confirm-1").click().run()
    assert not at.exception
    assert get_order_status(conn, 1)["status"] == "confirmed"
    assert stock_of(conn, RICE) == 48
    assert "Order #1 placed" in all_markdown(at)
    assert not [b for b in at.button if b.key == "confirm-1"]   # card is gone


def test_big_order_confirm_says_owner_must_approve(conn, app_env):
    with_model(app_env,
               tools(call("create_order", {"items": [{"product_id": GHEE, "quantity": 4}]})),
               text("ok"))
    at = run(customer_script)
    at.chat_input[0].set_value("4 kg ghee").run()
    assert "approved by the shop owner after you confirm" in "\n".join(c.value for c in at.caption)
    at.button(key="confirm-1").click().run()
    assert get_order_status(conn, 1)["status"] == "pending_approval"
    assert "owner's approval" in all_markdown(at)


def test_cancel_button_cancels_the_draft(conn, app_env):
    with_model(app_env,
               tools(call("create_order", {"items": [{"product_id": RICE, "quantity": 2}]})),
               text("ok"))
    at = run(customer_script)
    at.chat_input[0].set_value("2 kg rice").run()
    at.button(key="cancel-1").click().run()
    assert get_order_status(conn, 1)["status"] == "cancelled"
    assert "Order #1 cancelled" in all_markdown(at)


def test_typed_confirm_command_works_too(conn, app_env):
    with_model(app_env,
               tools(call("create_order", {"items": [{"product_id": RICE, "quantity": 1}]})),
               text("ok"))
    at = run(customer_script)
    at.chat_input[0].set_value("rice").run()
    at.chat_input[0].set_value("/confirm").run()   # model script is empty: it must not be called
    assert not at.exception
    assert get_order_status(conn, 1)["status"] == "confirmed"


def test_message_limit(conn, app_env):
    with_model(app_env, text("last answer"))
    at = AppTest.from_function(customer_script, default_timeout=10)
    at.session_state["sent"] = 19
    at.run()
    at.chat_input[0].set_value("one more").run()
    assert not at.exception
    assert at.chat_input[0].disabled
    assert "limit of 20 messages" in at.info[0].value
    assert "0 of 20 messages left" in at.caption[-1].value


# ---------- owner page ----------

def log_in(at, pin=PIN):
    at.text_input(key="pin").input(pin)
    at.button(key="login_btn").click().run()
    return at


def test_owner_page_needs_pin(conn, app_env):
    at = run(owner_script)
    assert at.text_input(key="pin")
    assert not at.tabs   # nothing shown before logging in


def test_wrong_pin_is_refused(conn, app_env):
    at = log_in(run(owner_script), "0000")
    assert "Wrong PIN" in at.error[0].value
    assert not at.tabs


def test_too_many_wrong_pins_locks_the_page(conn, app_env):
    at = run(owner_script)
    for _ in range(5):
        log_in(at, "0000")
    assert "Too many wrong PINs" in at.error[0].value
    assert not at.text_input   # no more tries in this session


def test_no_owner_pin_set(conn, app_env):
    app_env.delenv("OWNER_PIN")
    at = run(owner_script)
    assert "Set OWNER_PIN" in at.error[0].value


def test_owner_sees_orders_and_stock(conn, app_env):
    confirm_order(conn, create_order(conn, [{"product_id": GHEE, "quantity": 4}])["order_id"])
    at = log_in(run(owner_script))
    assert not at.exception
    assert [t.label for t in at.tabs] == ["Pending (1)", "All orders", "Stock (2 low)"]
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Awaiting approval"] == "1"
    assert metrics["Today's sales"] == "Rs 0"   # pending orders are not sales yet
    shown = page_text(at)
    assert "Customer · Pending approval" in shown and "Total Rs 10,400" in shown   # pending card
    assert "Pending approval - Rs 10,400" in shown           # all orders table
    assert "Ghee 1 kg Rs 2,600 6 Low" in shown               # stock table, low stock flagged


def test_owner_approves(conn, app_env):
    confirm_order(conn, create_order(conn, [{"product_id": GHEE, "quantity": 4}])["order_id"])
    at = log_in(run(owner_script))
    at.button(key="approve-1").click().run()
    assert not at.exception
    assert get_order_status(conn, 1)["status"] == "confirmed"
    assert "Order #1 approved" in at.success[0].value
    assert "No orders are waiting" in at.info[0].value


def test_owner_rejects_and_stock_comes_back(conn, app_env):
    confirm_order(conn, create_order(conn, [{"product_id": GHEE, "quantity": 4}])["order_id"])
    assert stock_of(conn, GHEE) == 6
    at = log_in(run(owner_script))
    at.button(key="reject-1").click().run()
    assert get_order_status(conn, 1)["status"] == "rejected"
    assert stock_of(conn, GHEE) == 10


def test_owner_logs_out(conn, app_env):
    at = log_in(run(owner_script))
    at.button(key="logout").click().run()
    assert at.text_input(key="pin")


# ---------- customer hears about the owner's decision ----------

def pending_order_in_app(conn, app_env):
    with_model(app_env,
               tools(call("create_order", {"items": [{"product_id": GHEE, "quantity": 4}]})),
               text("ok"))
    at = run(customer_script)
    at.chat_input[0].set_value("4 kg ghee").run()
    at.button(key="confirm-1").click().run()
    return at


def test_customer_sees_waiting_notice(conn, app_env):
    at = pending_order_in_app(conn, app_env)
    assert "Waiting for the shop owner to approve order #1" in at.info[0].value


def test_customer_is_notified_after_owner_approves(conn, app_env):
    at = pending_order_in_app(conn, app_env)
    approve_order(conn, 1)          # the owner, in another session
    at.run()                        # the page's next check
    assert not at.exception
    assert "The shop owner approved order #1" in all_markdown(at)
    assert not at.info              # waiting notice is gone


def test_customer_is_notified_after_owner_rejects(conn, app_env):
    at = pending_order_in_app(conn, app_env)
    reject_order(conn, 1)
    at.run()
    assert "did not approve order #1" in all_markdown(at)


def test_owner_approval_reaches_the_customer_end_to_end(conn, app_env):
    customer = pending_order_in_app(conn, app_env)
    owner = log_in(run(owner_script))
    owner.button(key="approve-1").click().run()
    customer.run()
    assert "approved order #1" in all_markdown(customer)
    assert all_markdown(customer).count("approved order #1") == 1   # not repeated
    customer.run()
    assert all_markdown(customer).count("approved order #1") == 1


# ---------- new UI pieces ----------

def test_welcome_and_suggestion_sends_a_message(conn, app_env):
    client = with_model(app_env, text("How many kg?"))
    at = run(customer_script)
    assert "Hi, I'm Sam" in page_text(at)
    at.button(key="suggestion-0").click().run()
    assert not at.exception
    assert client.requests[0]["messages"][-1]["content"] == "2 kg rice and a dozen eggs"
    assert [m.name for m in at.chat_message] == ["user", "assistant"]   # welcome is gone
    assert "19 of 20 messages left" in at.caption[-1].value


def test_shop_grid_shows_database_prices_and_stock(conn, app_env):
    with_model(app_env)
    at = run(customer_script)
    shown = page_text(at)
    assert "Basmati Rice 1 kg Rs 450 In stock" in shown
    assert "Salt 800 g Rs 60 Sold out" in shown
    assert at.button(key="add-7").disabled       # can't add a sold-out product


def test_customer_name_cannot_inject_html_on_owner_page(conn, app_env):
    evil = '<img src=x onerror=alert(1)>'
    confirm_order(conn, create_order(conn, [{"product_id": GHEE, "quantity": 4}], customer_name=evil)["order_id"])
    md = all_markdown(log_in(run(owner_script)))
    assert evil not in md
    assert "&lt;img src=x onerror=alert(1)&gt;" in md


def test_add_button_builds_a_draft_without_the_model(conn, app_env):
    client = with_model(app_env)            # empty script: any model call would fail the test
    at = run(customer_script)
    at.button(key="add-1").click().run()    # rice
    at.button(key="add-1").click().run()    # rice again
    at.button(key="add-2").click().run()    # eggs
    assert not at.exception
    assert client.requests == []
    order = get_order_status(conn, at.session_state.agent.draft_order_id)
    assert {i["name"]: i["quantity"] for i in order["items"]} == {"Basmati Rice": 2, "Eggs": 1}
    assert order["total"] == 1280
    assert "🧺 3 items · Rs 1,280" in page_text(at)              # basket in the banner
    statuses = [o["status"] for o in __import__("dukaan.orders", fromlist=["x"]).list_orders(conn)]
    assert statuses.count("draft") == 1                          # replaced drafts are cancelled


def test_category_filter(conn, app_env):
    with_model(app_env)
    at = run(customer_script)
    at.pills(key="category").set_value("Vegetables").run()
    shown = page_text(at)
    assert "Onions" in shown and "Potatoes" in shown
    assert "Basmati Rice" not in shown


def test_live_steps_are_shown_while_the_agent_works(conn, app_env):
    with_model(app_env,
               tools(call("search_products", {"queries": ["rice", "laptop"]})),
               text("We have rice."))
    at = run(customer_script)
    at.chat_input[0].set_value("rice and a laptop").run()
    assert not at.exception
    steps = " ".join(m.value for m in at.chat_message[1].markdown)
    assert "Searched: rice → Basmati Rice, laptop → not sold here" in steps


def test_order_progress_and_celebration(conn, app_env):
    with_model(app_env,
               tools(call("create_order", {"items": [{"product_id": RICE, "quantity": 1}]})),
               text("ok"))
    at = run(customer_script)
    at.chat_input[0].set_value("1 kg rice").run()
    assert "Your order 1 Draft 2 Placed" in page_text(at)        # progress: draft is current
    at.button(key="confirm-1").click().run()
    assert not at.exception
    assert "Order #1 · Confirmed ✓ Draft ✓ Placed" in page_text(at)
    assert any("Thank you for shopping" in t.value for t in at.toast)


def test_owner_sees_todays_sales_from_confirmed_orders(conn, app_env):
    # Rs 900 and Rs 1,590 confirmed today; a pending order is not a sale yet
    confirm_order(conn, create_order(conn, [{"product_id": RICE, "quantity": 2}])["order_id"])
    confirm_order(conn, create_order(conn, [{"product_id": RICE, "quantity": 1},
                                            {"product_id": 2, "quantity": 3}])["order_id"])
    confirm_order(conn, create_order(conn, [{"product_id": GHEE, "quantity": 4}])["order_id"])
    at = log_in(run(owner_script))
    metrics = {m.label: m.value for m in at.metric}
    assert metrics == {"Today's sales": "Rs 2,490", "Orders today": "2",
                       "Average order": "Rs 1,245", "Awaiting approval": "1"}
    assert "Best seller today: **Basmati Rice**" in "\n".join(c.value for c in at.caption)


# ---------- restock form ----------

def test_owner_restocks_from_the_stock_tab(conn, app_env):
    at = log_in(run(owner_script))
    assert at.selectbox(key="restock_product").value == 7     # Salt (0 in stock) is first
    at.selectbox(key="restock_product").set_value(GHEE)
    at.number_input(key="restock_qty").set_value(15)
    at.button(key="restock_btn").click().run()
    assert not at.exception
    assert stock_of(conn, GHEE) == 25
    assert "Added 15 × Ghee. Stock is now 25." in at.success[0].value


def test_restock_error_is_shown_in_red(conn, app_env, monkeypatch):
    from dukaan.orders import OrderError
    def failing(conn, product_id, quantity):
        raise OrderError("database busy")
    monkeypatch.setattr(owner_module, "restock", failing)
    at = log_in(run(owner_script))
    at.button(key="restock_btn").click().run()
    assert "Could not restock: database busy" in at.error[0].value
    assert not at.success


# ---------- author watermark ----------

def test_every_page_shows_the_author_watermark_and_footer(tmp_path, monkeypatch, remove_log_handlers):
    monkeypatch.setenv("DUKAAN_DB", str(tmp_path / "w.db"))
    monkeypatch.setenv("DUKAAN_LOG", str(tmp_path / "w.log"))
    monkeypatch.setattr(customer_module, "make_client", lambda: (FakeClient(), "test-model"))
    at = AppTest.from_file("../app.py", default_timeout=10)
    at.run()
    assert not at.exception, at.exception
    md = all_markdown(at)
    assert 'class="dk-watermark"' in md
    assert "%C2%A9%202026%20Nazeen%20Asif" in md                 # "© 2026 Nazeen Asif" in the pattern
    assert "© 2026 Nazeen Asif · All rights reserved" in md      # footer


def test_watermark_escapes_the_name():
    from dukaan.ui.style import footer, watermark
    name = '<script>alert(1)</script>'
    assert "<script>" not in watermark(name, 2026)
    assert "<script>" not in footer(name, 2026)
