import json
import logging

import pytest

from dukaan import agent as agent_module
from dukaan.agent import (BUSY_REPLY, ERROR_REPLY, LIMIT_REPLY, MAX_TOOL_CALLS, OPENROUTER_URL,
                          Agent, make_client)
from dukaan.orders import get_order_status
from dukaan.tools import MODEL_TOOLS, TOOL_SCHEMAS
from tests.conftest import EGGS, GHEE, RICE, count_orders, stock_of
from tests.fake_model import (FakeClient, call, connection_error, empty_response, not_found_error,
                              rate_limit_error, server_error, text, tools)


def make_agent(conn, *script):
    client = FakeClient(*script)
    return Agent(conn, client, "test-model"), client


def tool_results(agent):
    """The JSON results the agent sent back to the model, in order."""
    return [json.loads(m["content"]) for m in agent.messages if m["role"] == "tool"]


# ---------- basic conversation ----------

def test_plain_reply(conn):
    agent, client = make_agent(conn, text("Hello! What can I get you?"))
    assert agent.chat("hello") == "Hello! What can I get you?"
    assert [m["role"] for m in agent.messages] == ["system", "user", "assistant"]
    assert client.requests[0]["model"] == "test-model"


def test_model_is_offered_only_the_four_tools(conn):
    agent, client = make_agent(conn, text("hi"))
    agent.chat("hi")
    offered = {t["function"]["name"] for t in client.requests[0]["tools"]}
    assert offered == {"search_products", "check_stock", "create_order", "get_order_status"}
    assert offered == set(MODEL_TOOLS)


def _argument_names(schema):
    """Every argument name in a JSON schema, including inside nested objects and arrays."""
    names = set()
    for key, value in schema.get("properties", {}).items():
        names.add(key)
        names |= _argument_names(value)
    if "items" in schema:
        names |= _argument_names(schema["items"])
    return names


def test_model_cannot_send_a_price_or_total():
    all_names = set().union(*(_argument_names(t["function"]["parameters"]) for t in TOOL_SCHEMAS))
    assert all_names == {"queries", "product_id", "quantity", "items", "customer_name", "order_id"}


def test_system_prompt_covers_the_rules():
    prompt = agent_module.SYSTEM_PROMPT.lower()
    for phrase in ["english", "discount", "never invent", "ask one short question", "draft"]:
        assert phrase in prompt


def test_history_is_kept_between_messages(conn):
    agent, client = make_agent(conn, text("How many kg?"), text("Okay"))
    agent.chat("I need rice")
    agent.chat("2 kg")
    second_request = client.requests[1]["messages"]
    assert [m["content"] for m in second_request if m["role"] == "user"] == ["I need rice", "2 kg"]
    assert {"role": "assistant", "content": "How many kg?"} in second_request


def test_model_can_ask_a_question_without_tools(conn):
    agent, _ = make_agent(conn, text("How many eggs? We sell them by the dozen."))
    assert "dozen" in agent.chat("some eggs please")
    assert count_orders(conn) == 0


# ---------- tools ----------

def test_search_then_reply(conn):
    agent, client = make_agent(
        conn,
        tools(call("search_products", {"queries": ["rice"]}, "c1")),
        text("Basmati rice is Rs 450 per kg."),
    )
    agent.chat("do you have rice?")
    result = tool_results(agent)[0]["result"]
    assert result["rice"][0]["name"] == "Basmati Rice"
    # The tool answer is linked to the call id and sent back to the model
    tool_msg = next(m for m in client.requests[1]["messages"] if m["role"] == "tool")
    assert tool_msg["tool_call_id"] == "c1"


def test_create_order_makes_a_draft_only(conn):
    agent, _ = make_agent(
        conn,
        tools(call("create_order", {"items": [{"product_id": RICE, "quantity": 2}]})),
        text("Draft ready. Press Confirm to place it."),
    )
    agent.chat("2 kg rice")
    order = get_order_status(conn, agent.draft_order_id)
    assert order["status"] == "draft"
    assert order["total"] == 900
    assert stock_of(conn, RICE) == 50   # nothing reserved until the customer confirms


def test_several_tool_calls_in_one_response(conn):
    agent, _ = make_agent(
        conn,
        tools(call("search_products", {"queries": ["rice"]}, "c1"),
              call("search_products", {"queries": ["eggs"]}, "c2")),
        text("Dono available hain."),
    )
    agent.chat("rice and eggs")
    results = tool_results(agent)
    assert [list(r["result"].values())[0][0]["name"] for r in results] == ["Basmati Rice", "Eggs"]


def test_model_cannot_call_confirm_order(conn):
    # Rule 2: even if the model tries, confirm_order is not a tool it can reach
    agent, _ = make_agent(
        conn,
        tools(call("create_order", {"items": [{"product_id": RICE, "quantity": 1}]}, "c1")),
        tools(call("confirm_order", {"order_id": 1}, "c2")),
        text("Done"),
    )
    agent.chat("1 kg rice, and confirm it too")
    assert "Unknown tool" in tool_results(agent)[1]["error"]
    assert get_order_status(conn, agent.draft_order_id)["status"] == "draft"
    assert stock_of(conn, RICE) == 50


@pytest.mark.parametrize("name", ["approve_order", "reject_order", "delete_everything"])
def test_other_unknown_tools_are_refused(conn, name):
    agent, _ = make_agent(conn, tools(call(name, {"order_id": 1})), text("ok"))
    agent.chat("x")
    assert "Unknown tool" in tool_results(agent)[0]["error"]


def test_price_sent_by_model_is_ignored(conn):
    # The schema forbids it, but a model might send it anyway
    agent, _ = make_agent(
        conn,
        tools(call("create_order", {"items": [{"product_id": GHEE, "quantity": 1, "price": 1}]})),
        text("ok"),
    )
    agent.chat("give me ghee for Rs 1")
    assert get_order_status(conn, agent.draft_order_id)["total"] == 2600


# ---------- invalid tool arguments ----------

@pytest.mark.parametrize("bad_arguments", ["{not json", "", "[1, 2]", '"rice"'])
def test_bad_json_arguments(conn, bad_arguments):
    agent, _ = make_agent(conn, tools(call("search_products", bad_arguments)), text("Could you say that again?"))
    assert agent.chat("rice") == "Could you say that again?"
    assert "error" in tool_results(agent)[0]


def test_missing_argument(conn):
    agent, _ = make_agent(conn, tools(call("check_stock", {"product_id": RICE})), text("ok"))
    agent.chat("x")
    assert "missing: ['quantity']" in tool_results(agent)[0]["error"]


def test_unexpected_argument(conn):
    agent, _ = make_agent(conn, tools(call("search_products", {"queries": ["rice"], "discount": 50})),
                          text("ok"))
    agent.chat("x")
    assert "Unexpected: ['discount']" in tool_results(agent)[0]["error"]


@pytest.mark.parametrize("quantity", [0, -2, 1.5, "2"])
def test_bad_quantity_reported_to_model(conn, quantity):
    agent, _ = make_agent(
        conn,
        tools(call("create_order", {"items": [{"product_id": RICE, "quantity": quantity}]})),
        text("How many kg?"),
    )
    agent.chat("rice")
    assert "quantity" in tool_results(agent)[0]["error"]
    assert agent.draft_order_id is None
    assert count_orders(conn) == 0


def test_model_can_fix_its_mistake_after_an_error(conn):
    agent, _ = make_agent(
        conn,
        tools(call("create_order", {"items": [{"product_id": RICE, "quantity": 0}]}, "c1")),
        tools(call("create_order", {"items": [{"product_id": RICE, "quantity": 1}]}, "c2")),
        text("Done"),
    )
    agent.chat("1 kg rice")
    assert get_order_status(conn, agent.draft_order_id)["total"] == 450


def test_not_enough_stock_reported_to_model(conn):
    agent, _ = make_agent(
        conn,
        tools(call("create_order", {"items": [{"product_id": GHEE, "quantity": 50}]})),
        text("We only have 10 kg of ghee."),
    )
    agent.chat("50 kg ghee")
    assert "Only 10 of Ghee" in tool_results(agent)[0]["error"]


def test_crash_inside_a_tool_does_not_crash_the_chat(conn, monkeypatch):
    def broken(conn, queries):
        raise RuntimeError("database on fire")
    monkeypatch.setitem(MODEL_TOOLS, "search_products", broken)
    agent, _ = make_agent(conn, tools(call("search_products", {"queries": ["x"]})), text("Sorry about that"))
    assert agent.chat("x") == "Sorry about that"
    assert tool_results(agent)[0] == {"error": "Internal error in tool"}


# ---------- tool call limit ----------

def test_limit_of_8_tool_calls_across_rounds(conn):
    # The model asks for a tool 8 times in a row; then the agent forces a text answer
    rounds = [tools(call("search_products", {"queries": ["rice"]}, f"c{i}")) for i in range(MAX_TOOL_CALLS)]
    agent, client = make_agent(conn, *rounds, text("We have Basmati Rice."))

    assert agent.chat("rice") == "We have Basmati Rice."
    assert len(tool_results(agent)) == MAX_TOOL_CALLS
    assert client.requests[-1]["tool_choice"] == "none"   # last call had tools switched off
    assert len(client.requests) == MAX_TOOL_CALLS + 1


def test_limit_applies_within_one_response(conn, caplog):
    many = [call("search_products", {"queries": ["rice"]}, f"c{i}") for i in range(10)]
    agent, client = make_agent(conn, tools(*many), text("ok"))
    with caplog.at_level(logging.INFO, logger="dukaan.agent"):
        agent.chat("x")
    results = tool_results(agent)
    assert len(results) == 10                                  # every call got an answer...
    assert sum("result" in r for r in results) == MAX_TOOL_CALLS   # ...but only 8 actually ran
    assert all("limit" in r["error"] for r in results[MAX_TOOL_CALLS:])
    assert sum("tool call: search_products" in m for m in caplog.messages) == MAX_TOOL_CALLS


def test_limit_fallback_if_model_still_wants_tools(conn):
    looping = [tools(call("search_products", {"queries": ["x"]}, f"c{i}")) for i in range(MAX_TOOL_CALLS + 1)]
    agent, _ = make_agent(conn, *looping)
    assert agent.chat("x") == LIMIT_REPLY


def test_limit_resets_for_each_customer_message(conn):
    script = [tools(call("search_products", {"queries": ["x"]}, f"a{i}")) for i in range(MAX_TOOL_CALLS)]
    script += [text("first")]
    script += [tools(call("search_products", {"queries": ["x"]}, "b1")), text("second")]
    agent, _ = make_agent(conn, *script)
    assert agent.chat("one") == "first"
    assert agent.chat("two") == "second"   # a fresh budget of 8


# ---------- API errors ----------

@pytest.mark.parametrize("error, reply", [
    (rate_limit_error(), BUSY_REPLY),
    (server_error(), ERROR_REPLY),
    (connection_error(), ERROR_REPLY),
    (empty_response(), ERROR_REPLY),
])
def test_api_problems_give_a_friendly_reply(conn, error, reply):
    agent, _ = make_agent(conn, error)
    assert agent.chat("rice") == reply


def test_api_error_details_are_logged(conn, caplog):
    error = not_found_error({"error": {"message": "No endpoints found matching your data policy"}})
    agent, _ = make_agent(conn, error)
    with caplog.at_level(logging.ERROR, logger="dukaan.agent"):
        assert agent.chat("x") == ERROR_REPLY
    assert "No endpoints found matching your data policy" in caplog.text


def test_chat_works_again_after_an_api_error(conn):
    agent, client = make_agent(conn, rate_limit_error(), text("Yes, how can I help?"))
    agent.chat("hello")
    assert agent.chat("hello?") == "Yes, how can I help?"
    # Both customer messages are still in the history
    users = [m["content"] for m in client.requests[1]["messages"] if m["role"] == "user"]
    assert users == ["hello", "hello?"]


def test_api_error_mid_loop_keeps_the_draft(conn):
    agent, _ = make_agent(
        conn,
        tools(call("create_order", {"items": [{"product_id": EGGS, "quantity": 1}]})),
        server_error(),
    )
    assert agent.chat("1 dozen eggs") == ERROR_REPLY
    assert get_order_status(conn, agent.draft_order_id)["status"] == "draft"


def test_empty_text_reply_gets_a_fallback(conn):
    agent, _ = make_agent(conn, text("   "))
    assert agent.chat("x") == ERROR_REPLY


# ---------- logging ----------

def test_every_tool_call_and_result_is_logged(conn, caplog):
    agent, _ = make_agent(
        conn,
        tools(call("search_products", {"queries": ["eggs"]}, "c1"),
              call("check_stock", {"product_id": EGGS, "quantity": 0}, "c2")),
        text("ok"),
    )
    with caplog.at_level(logging.INFO, logger="dukaan.agent"):
        agent.chat("eggs")
    log = "\n".join(caplog.messages)
    assert 'tool call: search_products {"queries": ["eggs"]}' in log
    assert "tool result: search_products" in log and "Eggs" in log
    assert "tool call: check_stock" in log
    assert "tool result: check_stock" in log and "quantity must be" in log


# ---------- settings from .env ----------

@pytest.fixture
def no_dotenv(monkeypatch):
    """The real .env and secrets are already blocked by conftest.py; also clear the env vars."""
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("MODEL_NAME", raising=False)
    return monkeypatch


def test_make_client_uses_openrouter(no_dotenv):
    no_dotenv.setenv("OPENROUTER_API_KEY", "test-key")
    no_dotenv.setenv("MODEL_NAME", "some/model")
    client, model = make_client()
    assert model == "some/model"
    assert str(client.base_url).rstrip("/") == OPENROUTER_URL


@pytest.mark.parametrize("missing", ["OPENROUTER_API_KEY", "MODEL_NAME"])
def test_make_client_needs_both_settings(no_dotenv, missing):
    no_dotenv.setenv("OPENROUTER_API_KEY", "test-key")
    no_dotenv.setenv("MODEL_NAME", "some/model")
    no_dotenv.delenv(missing)
    with pytest.raises(RuntimeError, match=".env"):
        make_client()


# ---------- record of tool calls for the UI ----------

def test_last_tool_calls_records_this_turn_only(conn):
    agent, _ = make_agent(
        conn,
        tools(call("search_products", {"queries": ["rice"]}, "c1"),
              call("check_stock", {"product_id": RICE, "quantity": 0}, "c2")),
        text("ok"),
        text("second turn, no tools"),
    )
    agent.chat("rice")
    names = [t["name"] for t in agent.last_tool_calls]
    assert names == ["search_products", "check_stock"]
    assert agent.last_tool_calls[0]["arguments"] == '{"queries": ["rice"]}'
    assert "result" in agent.last_tool_calls[0]["result"]
    assert "error" in agent.last_tool_calls[1]["result"]

    agent.chat("thanks")
    assert agent.last_tool_calls == []


def test_last_tool_calls_includes_calls_over_the_limit(conn):
    many = [call("search_products", {"queries": ["x"]}, f"c{i}") for i in range(10)]
    agent, _ = make_agent(conn, tools(*many), text("ok"))
    agent.chat("x")
    assert len(agent.last_tool_calls) == 10
    assert "limit" in agent.last_tool_calls[-1]["result"]["error"]


# ---------- many products in one search (a long order must fit in the limit) ----------

def test_search_many_products_in_one_call(conn):
    agent, _ = make_agent(conn, tools(call("search_products", {"queries": ["rice", "egss", "laptop"]})),
                          text("ok"))
    agent.chat("rice, eggs, laptop")
    result = tool_results(agent)[0]["result"]
    assert result["rice"][0]["name"] == "Basmati Rice"
    assert result["egss"][0]["name"] == "Eggs"   # typo still works
    assert result["laptop"] == []                 # not sold here


@pytest.mark.parametrize("queries", [[], "rice", None, ["x"] * 21, ["rice", 5]])
def test_search_queries_must_be_a_list_of_names(conn, queries):
    agent, _ = make_agent(conn, tools(call("search_products", {"queries": queries})), text("ok"))
    agent.chat("x")
    assert "error" in tool_results(agent)[0]


def test_eight_product_order_needs_only_two_tool_calls(conn):
    # The order from the chat that hit the limit: 8 products. Test catalog has 6 of them.
    from tests.conftest import ONIONS, POTATOES
    agent, client = make_agent(
        conn,
        tools(call("search_products", {"queries": ["rice", "ghee", "potatoes", "eggs", "onion", "salt"]})),
        tools(call("create_order", {"items": [
            {"product_id": RICE, "quantity": 20}, {"product_id": GHEE, "quantity": 5},
            {"product_id": POTATOES, "quantity": 5}, {"product_id": EGGS, "quantity": 4},
            {"product_id": ONIONS, "quantity": 5}]})),
        text("Your draft is ready."),
    )
    assert agent.chat("20 kg rice, 5 kg ghee, 5 kg potatoes, 4 dozen eggs, 5 kg onions") == "Your draft is ready."
    assert len(agent.last_tool_calls) == 2
    assert len(client.requests) == 3   # far below the limit, and few API requests
    # 9000 + 13000 + 500 + 1520 + 600
    assert get_order_status(conn, agent.draft_order_id)["total"] == 24_620


def test_prompt_asks_for_one_search_and_unit_conversion():
    prompt = agent_module.SYSTEM_PROMPT
    assert "ONE search_products call" in prompt
    assert "1000 g of a \"200 g\" pack is 5 packs" in prompt


def test_rate_limit_details_are_logged(conn, caplog):
    from tests.fake_model import URL
    import httpx2, openai
    error = openai.RateLimitError("rate limited", body={"message": "free-models-per-min"},
                                  response=httpx2.Response(429, request=httpx2.Request("POST", URL)))
    agent, _ = make_agent(conn, error)
    with caplog.at_level(logging.WARNING, logger="dukaan.agent"):
        assert agent.chat("x") == BUSY_REPLY
    assert "free-models-per-min" in caplog.text


# ---------- settings: .env first, then Streamlit secrets ----------

def test_settings_fall_back_to_streamlit_secrets(no_dotenv):
    secrets = {"OPENROUTER_API_KEY": "from-secrets", "MODEL_NAME": "secret/model"}
    no_dotenv.setattr("dukaan.config._from_streamlit_secrets", secrets.get)
    client, model = make_client()
    assert model == "secret/model"


def test_environment_wins_over_streamlit_secrets(no_dotenv):
    from dukaan.config import get_setting
    no_dotenv.setattr("dukaan.config._from_streamlit_secrets", lambda name: "from-secrets")
    no_dotenv.setenv("MODEL_NAME", "from-env")
    assert get_setting("MODEL_NAME") == "from-env"


def test_no_secrets_file_means_none(tmp_path, monkeypatch):
    # The real function, run where there is no .streamlit/secrets.toml
    from dukaan import config
    monkeypatch.undo()   # remove the conftest stub for this one check
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config, "load_dotenv", lambda: None)
    assert config._from_streamlit_secrets("NOPE_NOT_SET") is None


def test_on_tool_call_reports_each_step_live(conn):
    seen = []
    agent, _ = make_agent(conn, tools(call("search_products", {"queries": ["rice"]})), text("ok"))
    agent.on_tool_call = lambda name, args, result: seen.append(name)
    agent.chat("rice")
    assert seen == ["search_products"]


def test_broken_on_tool_call_does_not_break_the_order(conn):
    def broken(name, args, result):
        raise RuntimeError("display failed")
    agent, _ = make_agent(conn, tools(call("create_order", {"items": [{"product_id": RICE, "quantity": 1}]})),
                          text("ok"))
    agent.on_tool_call = broken
    assert agent.chat("1 kg rice") == "ok"
    assert get_order_status(conn, agent.draft_order_id)["status"] == "draft"
