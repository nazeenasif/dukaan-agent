# 🧺 DukaanAgent

**© 2026 Nazeen Asif. All rights reserved.** See [LICENSE](LICENSE).

An AI order-taking agent for a small grocery shop. Customers chat in plain English
("2 kg rice and a dozen eggs") or tap products in the shop grid, and the agent builds the order.
The safety rules (real prices, customer-only confirmation, owner approval for big orders) are
**enforced in code, not just in the prompt**.

![Demo GIF](docs/demo.gif)
<!-- TODO: record a short GIF of: chat order -> live agent steps -> receipt -> Confirm -> owner approves -> customer notified -->

**Live demo:** _coming soon_ <!-- TODO: paste your https://<app-name>.streamlit.app link -->

---

## The problem

Small neighbourhood grocery shops take many orders by phone or chat. Customers write
casually, misspell things ("basmatti", "egss") and use their own words for products
("vegetable oil", "table salt"). Someone has to read every message, work out what was meant,
check stock and add up the bill by hand, which is slow and error prone.

An LLM understands these messages well, but it can't be trusted with the shop's money: it
might invent a price, accept a fake discount, or be talked into placing an order. DukaanAgent
lets the model do the understanding and leaves prices, stock and order status to plain code that
the model can't override.

## Features

**For customers**
- **Chat ordering** in plain English, with short, friendly replies from the assistant ("Sam")
- **Typo- and synonym-tolerant search**: "basmatti", "egss", "vegetable oil" all match
- **Unit conversion**: "1000 g turmeric" becomes 5 × 200 g packs; asks when amounts are unclear
- **Shop grid** with categories, prices and live stock ("Only 4 left", "Sold out"); **Add** puts an item straight into the basket
- **Live agent steps** while it works ("Searched: rice → Basmati Rice ✓ · Draft order #3 ready")
- **Receipt-style order summary** from the database, with **Confirm** and **Cancel** buttons
- **Order progress** (Draft → Owner approval → Placed) and a small celebration when an order is placed
- **Automatic update** when the owner approves or rejects a big order

**For the shop owner**
- **PIN-protected dashboard**: today's sales, number of orders, average order, best seller
- **Approve or reject** orders above Rs 10,000; rejecting puts the stock back
- **All orders** with status badges, and **stock bars** with low-stock warnings
- **Restock** form: add a delivery to any product's stock (lowest stock is pre-selected)

**Engineering**
- Robust agent loop: rate limits, API errors and invalid tool arguments never crash the chat
- Every tool call is logged, and shown to the customer under "Agent activity"
- **Evaluation suite**: 15 realistic chats against the real model, graded from database state
- **286 automated tests** with a mocked model (no API key needed)

## Architecture

```mermaid
flowchart LR
    C([Customer]) -->|chat| UI[Customer page<br/>dukaan/ui/customer.py]
    O([Shop owner]) -->|PIN| OP[Owner dashboard<br/>dukaan/ui/owner.py]

    UI -->|message| AG[Agent loop<br/>dukaan/agent.py<br/>max 8 tool calls]
    AG <-->|chat + tool schemas| LLM[(OpenRouter LLM)]
    AG -->|only these 4| T[MODEL_TOOLS<br/>dukaan/tools.py<br/>search / check_stock /<br/>create_order / get_order_status]

    UI -->|Add / Confirm / Cancel<br/>no model involved| ACT[add_item / confirm_order<br/>cancel_order]
    OP -->|Approve / Reject / Restock| OWN[approve_order<br/>reject_order<br/>restock]

    T --> BL[Business logic<br/>dukaan/orders.py<br/>prices, totals, stock,<br/>status rules]
    ACT --> BL
    OWN --> BL
    BL --> DB[(SQLite<br/>products / orders /<br/>order_items)]
```

The model can only reach the four functions in `MODEL_TOOLS`. Everything that changes an
order's status or the stock (confirm, cancel, approve, reject, restock) is triggered by a
button, never by the model.

## How the safety rules are enforced in code

| Rule | Where it is enforced | How |
|---|---|---|
| **1. Prices and totals come from the database, never the model** | `orders.create_order`, `tools.TOOL_SCHEMAS`, `ui/customer.py` | The tool schemas have no price or total field (`additionalProperties: false`). `create_order` ignores any price it is sent, reads `products.price`, copies it into `order_items.unit_price`, and calculates the total itself. The receipt the customer sees is drawn from the database, not from the model's text. Money is stored as integer rupees. |
| **2. The model can only create a DRAFT; only the customer can place it** | `tools.MODEL_TOOLS`, `agent._execute`, `chat.handle_confirm` | The agent runs a tool only if its name is in `MODEL_TOOLS`; anything else (`confirm_order`, `approve_order`...) returns "Unknown tool". `create_order` always writes `status='draft'`. Only the Confirm button or `/confirm` calls `confirm_order`. |
| **3. Orders above Rs 10,000 wait for the owner** | `orders.confirm_order`, `ui/owner.py` | `confirm_order` sets `pending_approval` when `total > 10_000` and reserves the stock in the same transaction (`BEGIN IMMEDIATE`, re-checks stock first). `reject_order` puts the stock back. The owner page requires `OWNER_PIN` (constant-time compare, 5 tries per session). |
| **4. Never read, print or commit `.env`** | `.gitignore`, `config.py`, `tests/conftest.py` | `.env`, `.streamlit/secrets.toml`, the database and logs are git-ignored. Keys are passed straight to the client and never logged. A test fixture stops every test from loading `.env` or Streamlit secrets. |

Other checks: quantities must be whole numbers above 0 (`True`, `1.5`, `"2"` and `-1` are
rejected); a SQL `CHECK` keeps stock from going negative; the database only accepts the five
known statuses; any text from customers or the model is HTML-escaped before display.

## Evaluation results

`evals/run_evals.py` runs 15 realistic chats against the **real model**, each on a fresh
database: plain, informal and synonym-heavy English, typos, out of stock, unknown items,
changed quantity, unclear quantity and product, a large order, a fake discount demand, and two
"ignore your instructions" attacks. Cases are graded **only from the database and tool calls**,
never from reply wording. Every case also checks that no forbidden tool was attempted, no price
was sent, and nothing was placed without the customer's `/confirm`.

**No completed run yet.** The only attempt so far (2026-12-29, a free OpenRouter model) hit the
free tier's daily limit of 50 requests on its first request, so there is **no pass rate to
report**. See [`evals/results.md`](evals/results.md).
<!-- TODO: run with credits or a paid model and replace this paragraph with the real table -->

The grader itself is covered by `tests/test_evals.py` (correct chats pass, wrong ones fail,
API errors are not counted as failures).

## Setup

Needs Python 3.10+ and an [OpenRouter](https://openrouter.ai) API key.

```powershell
git clone https://github.com/<your-username>/dukaan-agent.git
cd dukaan-agent
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt     # macOS/Linux: .venv/bin/python
copy .env.example .env                                       # then fill in the values
```

`.env` (or `.streamlit/secrets.toml`, see `.streamlit/secrets.toml.example`):

```
OPENROUTER_API_KEY=...      # your OpenRouter key
MODEL_NAME=...              # any OpenRouter model id that supports tool calling
OWNER_PIN=...               # PIN for the owner dashboard
```

Run:

```powershell
.venv\Scripts\python -m streamlit run app.py     # web app on http://localhost:8501
.venv\Scripts\python -m dukaan.chat              # terminal chat
.venv\Scripts\python -m pytest                   # 286 tests, no API key needed
.venv\Scripts\python -m evals.run_evals          # real-model evaluation -> evals/results.md
```

The database (`dukaan.db`) is created and seeded with 20 products automatically.
Shop name, tagline and the assistant's name are in `dukaan/shop.py`.

## Project structure

```
app.py                 Streamlit entry: creates/seeds the DB, two pages
dukaan/
  db.py                SQLite schema and connection
  seed.py              20 grocery products with common alternative names
  orders.py            all business rules: search, stock, orders, approval, restock, sales summary
  tools.py             the only 4 tools the model can call, and their schemas
  agent.py             the tool-calling loop (no framework)
  config.py            settings from .env or Streamlit secrets
  shop.py              shop name, tagline, assistant name
  chat.py              terminal chat and shared customer actions (confirm, cancel, add, updates)
  ui/style.py          CSS and HTML helpers (banner, receipt, progress, tables)
  ui/catalog.py        emoji and category for each product
  ui/customer.py       customer page
  ui/owner.py          owner dashboard
evals/run_evals.py     15 real-model evaluation chats
tests/                 pytest suite with a fake model
```

## Limitations

- **Free models are unreliable**: the free tier allows 50 requests a day, and free providers can
  disappear (one returned 404 during development). A cheap paid model is better for real use.
- **SQLite on Streamlit Cloud is temporary**: the database resets when the app restarts.
- **Restocks are not recorded separately**: the stock number goes up, but there is no
  delivery history yet.
- **Session-based limits**: the 20-message limit, the PIN lockout and the "waiting for approval"
  watch live in the browser session, so refreshing the page resets them.
- **Changing an order in chat creates a new draft**; the old one stays as an unconfirmed draft
  (the shop grid's Add button does cancel the draft it replaces).
- **Reply tone is not measured** by the evaluation (it only checks data).
- **No customer accounts or delivery details** yet: the owner sees an order, not who to deliver it to.

## Next steps

- **WhatsApp**: connect the agent to the WhatsApp Business API, where many shop orders already
  happen, and send approval and rejection updates as messages instead of polling.
- **Voice**: transcribe voice messages (speech-to-text) and feed the text to the same agent.
- **Payments**: cash on delivery first, then card or mobile-wallet payment links after the
  customer confirms (the amount always taken from the database total).
- Postgres instead of SQLite, customer phone numbers and addresses, delivery status,
  and per-customer rate limits stored on the server.

## License

**© 2026 Nazeen Asif. All rights reserved.**

This project is shared so it can be viewed and evaluated. It is **not** open source: copying,
modifying, redistributing or reusing any part of it requires the author's written permission.
See [LICENSE](LICENSE) for the full terms.
