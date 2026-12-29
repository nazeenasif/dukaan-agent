"""SQLite connection and schema for DukaanAgent."""

import os
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "dukaan.db"


def open_database():
    """Open the app's database, creating the tables if needed.

    DUKAAN_DB (read at call time) lets tests point the app at a temporary file.
    """
    conn = get_connection(os.getenv("DUKAAN_DB") or DB_PATH)
    init_db(conn)
    return conn

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT    NOT NULL UNIQUE,              -- English name
    aliases  TEXT    NOT NULL DEFAULT '',          -- other names customers use, comma-separated
    unit     TEXT    NOT NULL,                     -- e.g. '1 kg', '1 dozen'
    price    INTEGER NOT NULL CHECK (price >= 0),  -- whole rupees (Rs)
    stock    INTEGER NOT NULL CHECK (stock >= 0)
);

CREATE TABLE IF NOT EXISTS orders (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_name TEXT    NOT NULL DEFAULT '',
    status        TEXT    NOT NULL DEFAULT 'draft'
                  CHECK (status IN ('draft', 'pending_approval', 'confirmed',
                                    'rejected', 'cancelled')),
    total         INTEGER NOT NULL DEFAULT 0,      -- computed by code from order_items
    created_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS order_items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id   INTEGER NOT NULL REFERENCES orders(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    quantity   INTEGER NOT NULL CHECK (quantity > 0),
    unit_price INTEGER NOT NULL                    -- copied from products.price, never from the model
);
"""


def get_connection(db_path=DB_PATH):
    """Open a connection with rows accessible by column name and foreign keys on.

    isolation_level=None means autocommit: every statement is saved immediately,
    unless we open a transaction ourselves with BEGIN (see orders.transaction).
    """
    conn = sqlite3.connect(db_path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn):
    """Create the tables if they don't exist yet."""
    conn.executescript(SCHEMA)
