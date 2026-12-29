"""Seed the products table with 20 grocery items.

Run from the project root:  python -m dukaan.seed
Safe to run again: existing products (matched by name) are updated, not duplicated.
"""

from dukaan.db import get_connection, init_db

# (name, other English names customers use, unit, price in Rs, stock)
PRODUCTS = [
    ("Basmati Rice",       ["rice", "basmati", "long grain rice"],   "1 kg",      450,  100),
    ("Wheat Flour",        ["flour", "wheat", "chapati flour"],      "10 kg bag", 1300, 100),
    ("Sugar",              ["white sugar", "granulated sugar"],      "1 kg",      160,  100),
    ("Cooking Oil",        ["oil", "vegetable oil", "sunflower oil"], "1 litre",  580,  100),
    ("Ghee",               ["clarified butter", "butter ghee"],      "1 kg",      2600, 100),
    ("Milk",               ["fresh milk", "whole milk"],             "1 litre",   230,  100),
    ("Yogurt",             ["yoghurt", "curd", "plain yogurt"],      "1 kg",      260,  100),
    ("Eggs",               ["egg", "a dozen eggs"],                  "1 dozen",   380,  100),
    ("Black Tea",          ["tea", "tea leaves", "loose tea"],       "450 g",     1100, 100),
    ("Red Lentils",        ["lentils", "red lentil"],                "1 kg",      320,  100),
    ("Chickpeas",          ["chick peas", "garbanzo beans"],         "1 kg",      360,  100),
    ("Salt",               ["table salt", "iodised salt"],           "800 g",     60,   100),
    ("Red Chilli Powder",  ["chilli powder", "chili powder", "chilli"], "200 g",  280,  100),
    ("Turmeric Powder",    ["turmeric"],                             "200 g",     220,  100),
    ("Onions",             ["onion", "red onions"],                  "1 kg",      120,  100),
    ("Tomatoes",           ["tomato"],                               "1 kg",      150,  100),
    ("Potatoes",           ["potato"],                               "1 kg",      100,  100),
    ("Bread",              ["loaf", "white bread", "sliced bread"],  "1 loaf",    180,  100),
    ("Garlic",             ["garlic bulbs"],                         "250 g",     150,  100),
    ("Ginger",             ["ginger root", "fresh ginger"],          "250 g",     140,  100),
]


def seed(conn, products=PRODUCTS):
    """Insert or update every product in the list (tests pass their own list)."""
    for name, aliases, unit, price, stock in products:
        conn.execute(
            """
            INSERT INTO products (name, aliases, unit, price, stock)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                aliases = excluded.aliases,
                unit    = excluded.unit,
                price   = excluded.price,
                stock   = excluded.stock
            """,
            (name, ",".join(aliases), unit, price, stock),
        )


def ensure_seeded(conn):
    """Seed only if the products table is empty (used when the app starts)."""
    if conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
        seed(conn)


def print_products(conn):
    rows = conn.execute("SELECT * FROM products ORDER BY id").fetchall()
    print(f"{'ID':>2}  {'Name':<18} {'Unit':<10} {'Price (Rs)':>10} {'Stock':>5}  Aliases")
    print("-" * 85)
    for r in rows:
        print(f"{r['id']:>2}  {r['name']:<18} {r['unit']:<10} {r['price']:>10,} "
              f"{r['stock']:>5}  {r['aliases']}")
    print(f"\n{len(rows)} products")


if __name__ == "__main__":
    conn = get_connection()
    init_db(conn)
    seed(conn)
    print_products(conn)
    conn.close()
