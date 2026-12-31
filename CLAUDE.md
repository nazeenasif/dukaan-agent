# DukaanAgent

An AI agent that takes orders for a small grocery shop, in English only
("2 kg rice and a dozen eggs"). The UI and all text are English; do not add other languages.
Shop name, tagline and assistant name live in `dukaan/shop.py`.

## Hard rules (enforced in code, not only in the prompt)

1. **Prices and totals always come from the database, never the model.**
   The model only passes product ids/names and quantities. Code looks up `products.price`,
   copies it into `order_items.unit_price`, and computes `orders.total` itself.
2. **The model can only create a DRAFT order.**
   No tool given to the model can change an order's status. Only a customer action outside
   the model (the Streamlit "Confirm" button or typing `/confirm`) can place it.
3. **Orders above Rs 10,000 go to `pending_approval`** until the owner approves them
   (owner logs in with `OWNER_PIN`). Orders of Rs 10,000 or less go straight to `confirmed`.
4. **Never read, print or commit `.env`.** Use `.env.example` for documentation.
   `.env` and the database file are in `.gitignore`.

## Order statuses

```
draft ──/confirm──> confirmed              (total <= 10,000)
draft ──/confirm──> pending_approval ──owner approves──> confirmed
                                     └─owner rejects───> rejected
draft ──customer cancels──> cancelled
```

## Stack

- Python 3, SQLite (stdlib `sqlite3`)
- Streamlit for the UI
- pytest for tests
- `openai` package pointed at OpenRouter (`https://openrouter.ai/api/v1`)
- No agent framework: a plain tool-calling loop we write ourselves

## Folder structure

```
dukaan-agent/
├── CLAUDE.md
├── .env.example        # OPENROUTER_API_KEY, MODEL_NAME, OWNER_PIN (real values go in .env)
├── .gitignore
├── requirements.txt
├── app.py              # Streamlit entry: auto-creates/seeds DB, top navigation, 2 pages
├── .streamlit/config.toml
├── dukaan/
│   ├── __init__.py
│   ├── db.py           # SQLite connection + schema (products, orders, order_items)
│   ├── seed.py         # 20 grocery products; run: python -m dukaan.seed
│   ├── orders.py       # search, stock, draft/confirm/cancel/approve/reject, owner lists, sales summary
│   ├── shop.py         # shop name, tagline, assistant name, time zone
│   ├── config.py       # settings from env/.env, then Streamlit secrets
│   ├── ui/
│   │   ├── style.py    # CSS + HTML helpers (banner, receipt, progress steps, tables); escape all text
│   │   ├── catalog.py  # emoji + category per product (display only)
│   │   ├── customer.py # shop grid with Add, chat with live steps, receipt, Confirm/Cancel, progress
│   │   └── owner.py    # OWNER_PIN login (5 tries), today's sales, pending approvals, orders, stock bars
│   ├── tools.py        # MODEL_TOOLS + TOOL_SCHEMAS: the only tools the model may call
│   ├── agent.py        # OpenRouter tool-calling loop (max 8 tool calls per message)
│   └── chat.py         # terminal chat + shared customer actions: confirm, cancel, add_item, approvals
├── pytest.ini
└── tests/
    ├── conftest.py     # temp database with a fixed test catalog
    ├── fake_model.py   # scripted fake OpenAI client (no network, no key)
    ├── test_orders.py
    ├── test_agent.py
    ├── test_chat.py
    └── test_app.py     # Streamlit pages via AppTest (DUKAAN_DB points at a temp DB)
```

Do not use `st.dataframe`/`st.table` or charts: they import numpy, which this PC's Windows
Application Control policy blocks. Use markdown tables instead.

Tool calls and results are logged to `agent.log` (git-ignored). Tests must never load the
real `.env` or Streamlit secrets: `tests/conftest.py` blocks both for every test.
All settings are read through `dukaan/config.py:get_setting` (env/.env first, then st.secrets).

## Commands

```
python -m venv .venv && .venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -m dukaan.seed      # create + seed dukaan.db
.venv/Scripts/python -m pytest -q        # run tests
.venv/Scripts/python -m dukaan.chat      # terminal chat (needs .env)
.venv/Scripts/python -m streamlit run app.py   # web app on http://localhost:8501
.venv/Scripts/python -m evals.run_evals  # 15 chats vs the REAL model -> evals/results.md
```

Evals (`evals/run_evals.py`) judge only database state and tool calls, never reply wording.
Never weaken or delete an eval case to raise the pass rate; report failures and propose fixes.

## Ownership

© 2026 Nazeen Asif, all rights reserved (see `LICENSE`). Keep the author watermark and footer
(`dukaan/ui/style.py:watermark/footer`, name in `dukaan/shop.py:AUTHOR_NAME`) on every page,
and keep the copyright notice at the top and bottom of the README.

## Conventions

- Money is stored as whole rupees in `INTEGER` columns (no floats).
- Keep code simple and readable: small functions, no clever abstractions.
- Database file: `dukaan.db` in the project root (git-ignored).
