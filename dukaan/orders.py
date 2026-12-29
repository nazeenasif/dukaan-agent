"""Business logic for DukaanAgent: product search, stock checks and orders.

No AI here. Every price and total is read from the database (rule 1).

Functions the model may call (listed in tools.py):
    search_products, check_stock, create_order, get_order_status
Functions the model may NOT call (customer / owner actions only, rule 2 and 3):
    confirm_order, cancel_order, approve_order, reject_order, list_orders, list_products,
    sales_summary, restock

Every function takes `conn` (an open SQLite connection) as its first argument,
so the app uses the real database and tests use a temporary one.
"""

import difflib
from contextlib import contextmanager

APPROVAL_LIMIT = 10_000   # orders above this many rupees need the owner's approval
MATCH_THRESHOLD = 0.75    # how similar (0..1) a word must be to count as a match
MAX_RESULTS = 5


class OrderError(ValueError):
    """A request we refuse: bad input, unknown product/order, low stock or wrong status."""


@contextmanager
def transaction(conn):
    """Run a block as one all-or-nothing transaction.

    BEGIN IMMEDIATE takes the write lock straight away, so no other connection
    can change stock between our check and our update.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


# ---------- input checks ----------

def _check_positive_int(value, what):
    # bool is a subclass of int in Python, so True would otherwise count as 1
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise OrderError(f"{what} must be a whole number above 0, got {value!r}")


def _get_product(conn, product_id):
    _check_positive_int(product_id, "product_id")
    row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if row is None:
        raise OrderError(f"No product with id {product_id}")
    return row


def _get_order(conn, order_id):
    _check_positive_int(order_id, "order_id")
    row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if row is None:
        raise OrderError(f"No order with id {order_id}")
    return row


def _order_items(conn, order_id):
    return conn.execute(
        """
        SELECT oi.product_id, p.name, p.unit, oi.quantity, oi.unit_price
        FROM order_items oi JOIN products p ON p.id = oi.product_id
        WHERE oi.order_id = ?
        ORDER BY oi.id
        """,
        (order_id,),
    ).fetchall()


# ---------- tools the model may call ----------

def _match_score(query, candidate):
    """How well the query matches one name or alias, from 0 to 1."""
    if len(query) >= 3 and query in candidate:   # "rice" in "basmati rice"
        return 1.0
    # Compare against the whole name and each word, so "basmatti" matches "basmati"
    options = [candidate] + candidate.split()
    return max(difflib.SequenceMatcher(None, query, opt).ratio() for opt in options)


def search_products(conn, query):
    """Find products by name or synonym (alias), allowing small typos."""
    if not isinstance(query, str):
        raise OrderError("query must be text")
    query = " ".join(query.lower().split())   # lowercase, tidy spaces
    if not query:
        return []

    matches = []
    for row in conn.execute("SELECT * FROM products"):
        names = [row["name"].lower()] + [a.strip().lower() for a in row["aliases"].split(",") if a.strip()]
        score = max(_match_score(query, name) for name in names)
        if score >= MATCH_THRESHOLD:
            matches.append((score, row))

    # Exact matches beat typo matches: "red" must not also return "Bread"
    if any(score == 1.0 for score, _ in matches):
        matches = [m for m in matches if m[0] == 1.0]

    matches.sort(key=lambda m: (-m[0], m[1]["id"]))   # best match first
    return [
        {"id": r["id"], "name": r["name"], "unit": r["unit"], "price": r["price"], "stock": r["stock"]}
        for _, r in matches[:MAX_RESULTS]
    ]


def check_stock(conn, product_id, quantity):
    """Say whether `quantity` of a product is available right now."""
    _check_positive_int(quantity, "quantity")
    product = _get_product(conn, product_id)
    return {
        "product_id": product["id"],
        "name": product["name"],
        "requested": quantity,
        "available": product["stock"],
        "in_stock": quantity <= product["stock"],
    }


def create_order(conn, items, customer_name=""):
    """Create a DRAFT order. items = [{"product_id": 1, "quantity": 2}, ...]

    Any "price" or "total" the caller sends is ignored: prices come from the database.
    A draft does not reserve stock; confirm_order does that.
    """
    if not isinstance(items, list) or not items:
        raise OrderError("items must be a non-empty list")
    if not isinstance(customer_name, str):
        raise OrderError("customer_name must be text")

    # Validate every item and add up repeats of the same product
    quantities = {}
    for item in items:
        if not isinstance(item, dict) or "product_id" not in item or "quantity" not in item:
            raise OrderError("each item needs a product_id and a quantity")
        product_id, quantity = item["product_id"], item["quantity"]
        _check_positive_int(product_id, "product_id")
        _check_positive_int(quantity, "quantity")
        quantities[product_id] = quantities.get(product_id, 0) + quantity

    with transaction(conn):
        lines = []
        for product_id, quantity in quantities.items():
            product = _get_product(conn, product_id)
            if quantity > product["stock"]:
                raise OrderError(f"Only {product['stock']} of {product['name']} in stock, asked for {quantity}")
            lines.append((product_id, quantity, product["price"]))   # price from the DB

        total = sum(quantity * price for _, quantity, price in lines)
        cursor = conn.execute(
            "INSERT INTO orders (customer_name, status, total) VALUES (?, 'draft', ?)",
            (customer_name, total),
        )
        order_id = cursor.lastrowid
        conn.executemany(
            "INSERT INTO order_items (order_id, product_id, quantity, unit_price) VALUES (?, ?, ?, ?)",
            [(order_id, product_id, quantity, price) for product_id, quantity, price in lines],
        )
    return get_order_status(conn, order_id)


def get_order_status(conn, order_id):
    """Return an order with its status, items and total."""
    order = _get_order(conn, order_id)
    items = [
        {
            "product_id": r["product_id"],
            "name": r["name"],
            "unit": r["unit"],
            "quantity": r["quantity"],
            "unit_price": r["unit_price"],
            "line_total": r["quantity"] * r["unit_price"],
        }
        for r in _order_items(conn, order_id)
    ]
    return {
        "order_id": order["id"],
        "customer_name": order["customer_name"],
        "status": order["status"],
        "total": order["total"],
        "created_at": order["created_at"],
        "items": items,
    }


# ---------- customer and owner actions: NEVER given to the model ----------

def confirm_order(conn, order_id):
    """Customer presses Confirm (or types /confirm). Places a draft order.

    In one transaction: re-check stock for every item, then reduce it.
    If any item is short, nothing changes and the order stays a draft.
    Totals above APPROVAL_LIMIT go to pending_approval with their stock reserved.
    """
    with transaction(conn):
        order = _get_order(conn, order_id)
        if order["status"] != "draft":
            raise OrderError(f"Order {order_id} is {order['status']}, only a draft can be confirmed")

        items = _order_items(conn, order_id)
        for item in items:
            stock = conn.execute("SELECT stock FROM products WHERE id = ?", (item["product_id"],)).fetchone()["stock"]
            if item["quantity"] > stock:
                raise OrderError(f"Only {stock} of {item['name']} left, order needs {item['quantity']}")

        for item in items:
            conn.execute(
                "UPDATE products SET stock = stock - ? WHERE id = ?",
                (item["quantity"], item["product_id"]),
            )

        new_status = "pending_approval" if order["total"] > APPROVAL_LIMIT else "confirmed"
        conn.execute("UPDATE orders SET status = ? WHERE id = ?", (new_status, order_id))
    return get_order_status(conn, order_id)


def cancel_order(conn, order_id):
    """Customer presses Cancel on their draft. A draft holds no stock, so nothing to give back."""
    with transaction(conn):
        order = _get_order(conn, order_id)
        if order["status"] != "draft":
            raise OrderError(f"Order {order_id} is {order['status']}, only a draft can be cancelled")
        conn.execute("UPDATE orders SET status = 'cancelled' WHERE id = ?", (order_id,))
    return get_order_status(conn, order_id)


def approve_order(conn, order_id):
    """Owner approves a pending order. Its stock is already reserved."""
    with transaction(conn):
        order = _get_order(conn, order_id)
        if order["status"] != "pending_approval":
            raise OrderError(f"Order {order_id} is {order['status']}, only pending_approval can be approved")
        conn.execute("UPDATE orders SET status = 'confirmed' WHERE id = ?", (order_id,))
    return get_order_status(conn, order_id)


def reject_order(conn, order_id):
    """Owner rejects a pending order. The reserved stock goes back on the shelf."""
    with transaction(conn):
        order = _get_order(conn, order_id)
        if order["status"] != "pending_approval":
            raise OrderError(f"Order {order_id} is {order['status']}, only pending_approval can be rejected")
        for item in _order_items(conn, order_id):
            conn.execute(
                "UPDATE products SET stock = stock + ? WHERE id = ?",
                (item["quantity"], item["product_id"]),
            )
        conn.execute("UPDATE orders SET status = 'rejected' WHERE id = ?", (order_id,))
    return get_order_status(conn, order_id)


# ---------- owner views: NEVER given to the model ----------

def list_orders(conn, status=None):
    """All orders, newest first, optionally only one status (e.g. 'pending_approval')."""
    if status is None:
        rows = conn.execute("SELECT id FROM orders ORDER BY id DESC").fetchall()
    else:
        rows = conn.execute("SELECT id FROM orders WHERE status = ? ORDER BY id DESC", (status,)).fetchall()
    return [get_order_status(conn, row["id"]) for row in rows]


def list_products(conn):
    """Every product with its current stock (owner's stock table, customer price list)."""
    rows = conn.execute("SELECT id, name, aliases, unit, price, stock FROM products ORDER BY name").fetchall()
    return [dict(row) for row in rows]


def sales_summary(conn, utc_offset_hours=5):
    """Today's confirmed sales in shop time (orders are stored in UTC)."""
    shift = f"{utc_offset_hours:+d} hours"
    today = "date(o.created_at, :shift) = date('now', :shift)"
    totals = conn.execute(
        f"SELECT COUNT(*) AS n, COALESCE(SUM(o.total), 0) AS revenue FROM orders o "
        f"WHERE o.status = 'confirmed' AND {today}", {"shift": shift},
    ).fetchone()
    best = conn.execute(
        f"""SELECT p.name, SUM(oi.quantity) AS qty
            FROM order_items oi JOIN orders o ON o.id = oi.order_id JOIN products p ON p.id = oi.product_id
            WHERE o.status = 'confirmed' AND {today}
            GROUP BY p.id ORDER BY qty DESC, p.name LIMIT 1""", {"shift": shift},
    ).fetchone()
    count, revenue = totals["n"], totals["revenue"]
    return {
        "orders": count,
        "revenue": revenue,
        "average": revenue // count if count else 0,
        "best_seller": best["name"] if best else None,
    }


MAX_RESTOCK = 10_000   # per delivery; catches typos like an extra zero or two


def restock(conn, product_id, quantity):
    """Owner adds `quantity` units of a product to stock. Never given to the model."""
    _check_positive_int(quantity, "quantity")
    if quantity > MAX_RESTOCK:
        raise OrderError(f"quantity must be at most {MAX_RESTOCK:,} per restock, got {quantity:,}")
    with transaction(conn):
        _get_product(conn, product_id)   # raises for an unknown or invalid id
        conn.execute("UPDATE products SET stock = stock + ? WHERE id = ?", (quantity, product_id))
    row = conn.execute("SELECT id, name, unit, price, stock FROM products WHERE id = ?", (product_id,)).fetchone()
    return dict(row)
