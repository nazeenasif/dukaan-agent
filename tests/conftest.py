"""Shared test setup: a fresh temporary database with a small, fixed catalog.

Tests use their own products (not the shop's real list) so changing real
prices in seed.py never breaks a test.
"""

import pytest

from dukaan.db import get_connection, init_db
from dukaan.seed import seed

# ids are assigned in this order: 1, 2, 3, ...
TEST_PRODUCTS = [
    ("Basmati Rice",      ["rice", "basmati"],              "1 kg",    450,  50),   # 1
    ("Eggs",              ["egg"],                          "1 dozen", 380,  30),   # 2
    ("Onions",            ["onion"],                        "1 kg",    120,  100),  # 3
    ("Ghee",              ["clarified butter"],             "1 kg",    2600, 10),   # 4
    ("Red Chilli Powder", ["chilli powder", "chilli"],      "200 g",   280,  40),   # 5
    ("Potatoes",          ["potato"],                       "1 kg",    100,  100),  # 6
    ("Salt",              ["table salt"],                   "800 g",   60,   0),    # 7 out of stock
    ("Red Lentils",       ["lentils"],                      "1 kg",    320,  35),   # 8
    ("Bread",             ["loaf", "white bread"],          "1 loaf",  180,  25),   # 9 "bread" looks like "red"
]

RICE, EGGS, ONIONS, GHEE, CHILLI, POTATOES, SALT, LENTILS, BREAD = range(1, 10)


@pytest.fixture(autouse=True)
def never_read_real_secrets(monkeypatch):
    """Every test: no .env loading and no Streamlit secrets (rule 4).
    Tests that need a setting set it with monkeypatch.setenv."""
    monkeypatch.setattr("dukaan.config.load_dotenv", lambda: None)
    monkeypatch.setattr("dukaan.config._from_streamlit_secrets", lambda name: None)


@pytest.fixture
def conn(tmp_path):
    connection = get_connection(tmp_path / "test.db")
    init_db(connection)
    seed(connection, TEST_PRODUCTS)
    yield connection
    connection.close()


def stock_of(conn, product_id):
    return conn.execute("SELECT stock FROM products WHERE id = ?", (product_id,)).fetchone()["stock"]


def count_orders(conn):
    return conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
