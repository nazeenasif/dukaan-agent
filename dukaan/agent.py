"""The agent loop: send the conversation to the model, run the tools it asks for,
repeat until it answers in text. No framework, just the openai package pointed at OpenRouter.

The model only ever reaches the four functions in tools.MODEL_TOOLS.
Placing an order (confirm_order) happens outside this file, in chat.py.
"""

import json
import logging

import openai

from dukaan.config import get_setting
from dukaan.orders import OrderError
from dukaan.shop import HELPER_NAME, SHOP_NAME
from dukaan.tools import MODEL_TOOLS, TOOL_SCHEMAS

logger = logging.getLogger(__name__)

OPENROUTER_URL = "https://openrouter.ai/api/v1"
MAX_TOOL_CALLS = 8   # per customer message

SYSTEM_PROMPT = f"""You are {HELPER_NAME}, the friendly order assistant at {SHOP_NAME}, a small
grocery shop. You take customers' orders.

Language: always reply in clear, simple English. Keep replies short (1-3 sentences) and friendly.

Rules:
- Only sell products you found with search_products. Never invent products, prices or stock.
- Never offer, promise or agree to discounts, deals, free items or credit. Prices are fixed.
- Prices and totals come only from tool results. Do not calculate or guess them yourself.
- If the product or the quantity is unclear (e.g. "some milk", "a few eggs", or several products
  match), ask one short question before creating an order.
- Search for ALL the products the customer mentioned in ONE search_products call.
- Quantities are whole numbers of the product's unit (e.g. Eggs are sold per dozen). Convert
  to the unit: 1000 g of a "200 g" pack is 5 packs; 1 kg of a "1 kg" item is 1. If the amount
  does not divide into whole units, ask the customer.
- create_order checks stock itself, so you do not need check_stock first.
- When you know every item and quantity, call create_order with the full list. This only makes a
  DRAFT. You cannot place orders. Tell the customer to check the order summary and press
  Confirm (or type /confirm) to place it.
- If the customer changes the order, call create_order again with the full updated list.
- Orders above Rs 10,000 need the shop owner's approval after the customer confirms. If the
  customer asks whether an order is approved, check with get_order_status.
- If a tool returns an error, fix your arguments or explain the problem to the customer."""

BUSY_REPLY = "Sorry, we're busy right now. Please try again in a moment."
ERROR_REPLY = "Sorry, something went wrong. Please try again."
LIMIT_REPLY = "Sorry, I couldn't finish that. Could you say it more simply?"

_SCHEMAS_BY_NAME = {s["function"]["name"]: s["function"]["parameters"] for s in TOOL_SCHEMAS}


class EmptyResponseError(Exception):
    """The API answered but sent no message (OpenRouter does this on some upstream errors)."""


def make_client():
    """Build an OpenRouter client from .env or Streamlit secrets. Returns (client, model_name).

    The key is passed straight to the client and never printed or logged.
    """
    api_key = get_setting("OPENROUTER_API_KEY")
    model = get_setting("MODEL_NAME")
    if not api_key or not model:
        raise RuntimeError("Set OPENROUTER_API_KEY and MODEL_NAME in .env or Streamlit secrets "
                           "(see .env.example).")
    # max_retries: the openai package retries rate limits (429) and server errors
    # with increasing waits before giving up.
    client = openai.OpenAI(base_url=OPENROUTER_URL, api_key=api_key, max_retries=3, timeout=60)
    return client, model


class Agent:
    def __init__(self, conn, client, model):
        self.conn = conn
        self.client = client
        self.model = model
        self.messages = [{"role": "system", "content": SYSTEM_PROMPT}]   # full history
        self.draft_order_id = None   # the latest draft the model created
        self.awaiting_approval = []  # ids of this customer's orders waiting for the owner
        self.last_tool_calls = []    # what the tools did for the latest message (shown in the UI)
        self.on_tool_call = None     # optional callback(name, arguments, result), for live progress

    def chat(self, user_text):
        """Handle one customer message and return the reply text. Never raises for API problems."""
        self.messages.append({"role": "user", "content": user_text})
        self.last_tool_calls = []
        try:
            return self._run_loop()
        except openai.RateLimitError as error:
            # the body says which limit was hit (e.g. per-minute or per-day for free models)
            logger.warning("rate limited by the API (after retries) body=%s", getattr(error, "body", None))
            return BUSY_REPLY
        except (openai.APIError, EmptyResponseError) as error:
            # error.body holds the provider's explanation (e.g. "No endpoints found ...")
            logger.error("model API error: %r body=%s", error, getattr(error, "body", None))
            return ERROR_REPLY

    def add_note(self, text):
        """Record something the app (not the model) told the customer, e.g. 'Order #3 placed'."""
        self.messages.append({"role": "assistant", "content": text})

    # ---------- the loop ----------

    def _run_loop(self):
        tool_calls_used = 0
        while tool_calls_used < MAX_TOOL_CALLS:
            message = self._ask_model()
            if not message.tool_calls:   # a plain text answer: we're done
                return self._finish(message.content)

            self.messages.append({
                "role": "assistant",
                "content": message.content,
                "tool_calls": [
                    {"id": c.id, "type": "function",
                     "function": {"name": c.function.name, "arguments": c.function.arguments}}
                    for c in message.tool_calls
                ],
            })
            # Every tool call must get an answer, even ones over the limit
            for call in message.tool_calls:
                if tool_calls_used < MAX_TOOL_CALLS:
                    result = self._run_tool(call.function.name, call.function.arguments)
                    tool_calls_used += 1
                else:
                    result = {"error": f"Tool call limit ({MAX_TOOL_CALLS}) reached. Reply to the customer now."}
                    self.last_tool_calls.append(
                        {"name": call.function.name, "arguments": call.function.arguments, "result": result})
                self.messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)})

        # Limit reached: one last call with tools switched off, so the model must answer in text
        logger.warning("tool call limit reached (%d)", MAX_TOOL_CALLS)
        message = self._ask_model(tool_choice="none")
        return self._finish(None if message.tool_calls else message.content, fallback=LIMIT_REPLY)

    def _ask_model(self, tool_choice="auto"):
        response = self.client.chat.completions.create(
            model=self.model,
            messages=self.messages,
            tools=TOOL_SCHEMAS,
            tool_choice=tool_choice,
            temperature=0.3,
        )
        if not getattr(response, "choices", None):
            raise EmptyResponseError("no choices in response")
        return response.choices[0].message

    def _finish(self, text, fallback=ERROR_REPLY):
        text = (text or "").strip() or fallback
        self.messages.append({"role": "assistant", "content": text})
        return text

    # ---------- running one tool ----------

    def _run_tool(self, name, arguments_json):
        """Run one tool call safely. Bad input becomes an {"error": ...} the model can read."""
        logger.info("tool call: %s %s", name, arguments_json)
        result = self._execute(name, arguments_json)
        logger.info("tool result: %s %s", name, json.dumps(result))
        self.last_tool_calls.append({"name": name, "arguments": arguments_json, "result": result})
        if self.on_tool_call:
            try:
                self.on_tool_call(name, arguments_json, result)
            except Exception:   # a display problem must never break the order
                logger.exception("on_tool_call callback failed")
        return result

    def _execute(self, name, arguments_json):
        if name not in MODEL_TOOLS:
            return {"error": f"Unknown tool '{name}'. You can only use: {', '.join(MODEL_TOOLS)}"}

        try:
            args = json.loads(arguments_json or "{}")
        except json.JSONDecodeError:
            return {"error": "Arguments were not valid JSON"}
        if not isinstance(args, dict):
            return {"error": "Arguments must be a JSON object"}

        schema = _SCHEMAS_BY_NAME[name]
        unexpected = set(args) - set(schema["properties"])
        missing = set(schema["required"]) - set(args)
        if unexpected or missing:
            return {"error": f"Wrong arguments. Unexpected: {sorted(unexpected)}, missing: {sorted(missing)}"}

        try:
            result = MODEL_TOOLS[name](self.conn, **args)
        except OrderError as error:   # our own validation: show the model the reason
            return {"error": str(error)}
        except Exception:             # a bug: log it, but keep the chat alive
            logger.exception("tool %s crashed", name)
            return {"error": "Internal error in tool"}

        if name == "create_order":
            self.draft_order_id = result["order_id"]
        return {"result": result}
