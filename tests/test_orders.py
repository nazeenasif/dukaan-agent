import pytest

from dukaan.orders import (
    OrderError,
    approve_order,
    cancel_order,
    check_stock,
    confirm_order,
    create_order,
    get_order_status,
    list_orders,
    list_products,
    reject_order,
    restock,
    sales_summary,
    search_products,
)
from dukaan.tools import MODEL_TOOLS
from tests.conftest import CHILLI, EGGS, GHEE, ONIONS, POTATOES, RICE, SALT, count_orders, stock_of

# Values the model might send that are not a valid quantity
BAD_QUANTITIES = [0, -1, -50, 1.5, 2.0, "2", None, True, [1]]
BAD_IDS = [0, -1, 1.0, "1", None, True]


def names(results):
    return [r["name"] for r in results]


def place(conn, items):
    """Create a draft and confirm it, as a customer would."""
    return confirm_order(conn, create_order(conn, items)["order_id"])


# ---------- search_products ----------

class TestSearchProducts:
    @pytest.mark.parametrize("query, expected", [
        ("Basmati Rice", "Basmati Rice"),   # full English name
        ("BASMATI RICE", "Basmati Rice"),   # any case
        ("rice", "Basmati Rice"),           # one word of the name
        ("red chilli", "Red Chilli Powder"),  # part of a multi-word name
        ("basmati", "Basmati Rice"),        # alias (another name customers use)
        ("  Rice  ", "Basmati Rice"),       # extra spaces
        ("chilli powder", "Red Chilli Powder"),  # multi-word alias
        ("potato", "Potatoes"),
    ])
    def test_exact_names_and_aliases(self, conn, query, expected):
        assert names(search_products(conn, query))[0] == expected

    @pytest.mark.parametrize("typo, expected", [
        ("basmatti", "Basmati Rice"),
        ("egss", "Eggs"),
        ("onoins", "Onions"),
        ("potatos", "Potatoes"),
        ("ghie", "Ghee"),
        ("slat", "Salt"),
    ])
    def test_small_typos(self, conn, typo, expected):
        assert names(search_products(conn, typo))[0] == expected

    def test_words_shared_by_several_products_return_all(self, conn):
        # "red" is also a close typo-match for "bread", but exact matches win alone
        assert names(search_products(conn, "red")) == ["Red Chilli Powder", "Red Lentils"]

    @pytest.mark.parametrize("query", ["xyzqq", "laptop", "a", "zz"])
    def test_no_match(self, conn, query):
        assert search_products(conn, query) == []

    @pytest.mark.parametrize("query", ["", "   "])
    def test_empty_query(self, conn, query):
        assert search_products(conn, query) == []

    @pytest.mark.parametrize("query", [None, 5, ["rice"]])
    def test_non_text_query_rejected(self, conn, query):
        with pytest.raises(OrderError):
            search_products(conn, query)

    def test_result_has_database_price_and_stock(self, conn):
        assert search_products(conn, "rice")[0] == {
            "id": RICE, "name": "Basmati Rice", "unit": "1 kg", "price": 450, "stock": 50,
        }

    def test_out_of_stock_product_still_found(self, conn):
        # The model should be able to say "salt is sold out", not "we don't sell it"
        assert search_products(conn, "salt")[0]["stock"] == 0


# ---------- check_stock ----------

class TestCheckStock:
    def test_enough_stock(self, conn):
        result = check_stock(conn, RICE, 2)
        assert result == {"product_id": RICE, "name": "Basmati Rice",
                          "requested": 2, "available": 50, "in_stock": True}

    def test_exactly_all_stock(self, conn):
        assert check_stock(conn, RICE, 50)["in_stock"] is True

    def test_more_than_stock(self, conn):
        assert check_stock(conn, RICE, 51)["in_stock"] is False

    def test_out_of_stock_product(self, conn):
        assert check_stock(conn, SALT, 1)["in_stock"] is False

    def test_unknown_product(self, conn):
        with pytest.raises(OrderError, match="No product"):
            check_stock(conn, 999, 1)

    @pytest.mark.parametrize("quantity", BAD_QUANTITIES)
    def test_bad_quantity(self, conn, quantity):
        with pytest.raises(OrderError, match="quantity"):
            check_stock(conn, RICE, quantity)

    @pytest.mark.parametrize("product_id", BAD_IDS)
    def test_bad_product_id(self, conn, product_id):
        with pytest.raises(OrderError, match="product_id"):
            check_stock(conn, product_id, 1)


# ---------- create_order ----------

class TestCreateOrder:
    def test_creates_draft_with_database_total(self, conn):
        order = create_order(conn, [{"product_id": RICE, "quantity": 2}], customer_name="Ali")
        assert order["status"] == "draft"
        assert order["customer_name"] == "Ali"
        assert order["total"] == 900
        assert order["items"] == [{"product_id": RICE, "name": "Basmati Rice", "unit": "1 kg",
                                   "quantity": 2, "unit_price": 450, "line_total": 900}]

    def test_several_items(self, conn):
        order = create_order(conn, [
            {"product_id": RICE, "quantity": 2},    # 900
            {"product_id": EGGS, "quantity": 1},    # 380
            {"product_id": ONIONS, "quantity": 3},  # 360
        ])
        assert order["total"] == 1640
        assert len(order["items"]) == 3

    def test_ignores_price_and_total_sent_by_caller(self, conn):
        # Rule 1: even if the model invents a price, the database price wins
        order = create_order(conn, [{"product_id": GHEE, "quantity": 1, "price": 1, "total": 1}])
        assert order["items"][0]["unit_price"] == 2600
        assert order["total"] == 2600

    def test_same_product_twice_is_merged(self, conn):
        order = create_order(conn, [{"product_id": EGGS, "quantity": 1},
                                    {"product_id": EGGS, "quantity": 2}])
        assert len(order["items"]) == 1
        assert order["items"][0]["quantity"] == 3
        assert order["total"] == 1140

    def test_merged_quantity_is_stock_checked(self, conn):
        with pytest.raises(OrderError, match="in stock"):
            create_order(conn, [{"product_id": GHEE, "quantity": 6},
                                {"product_id": GHEE, "quantity": 5}])   # 11 > 10

    def test_draft_does_not_change_stock(self, conn):
        create_order(conn, [{"product_id": RICE, "quantity": 5}])
        assert stock_of(conn, RICE) == 50

    def test_price_change_later_does_not_change_existing_order(self, conn):
        order = create_order(conn, [{"product_id": RICE, "quantity": 1}])
        conn.execute("UPDATE products SET price = 999 WHERE id = ?", (RICE,))
        again = get_order_status(conn, order["order_id"])
        assert again["items"][0]["unit_price"] == 450
        assert again["total"] == 450

    @pytest.mark.parametrize("items", [[], None, {}, "rice", {"product_id": RICE, "quantity": 1}])
    def test_items_must_be_non_empty_list(self, conn, items):
        with pytest.raises(OrderError, match="non-empty list"):
            create_order(conn, items)
        assert count_orders(conn) == 0

    @pytest.mark.parametrize("item", [
        {"product_id": RICE},          # no quantity
        {"quantity": 1},               # no product
        "rice",                        # not a dict
        None,
    ])
    def test_item_missing_fields(self, conn, item):
        with pytest.raises(OrderError, match="product_id and a quantity"):
            create_order(conn, [item])
        assert count_orders(conn) == 0

    @pytest.mark.parametrize("quantity", BAD_QUANTITIES)
    def test_bad_quantity(self, conn, quantity):
        with pytest.raises(OrderError, match="quantity"):
            create_order(conn, [{"product_id": RICE, "quantity": quantity}])
        assert count_orders(conn) == 0

    def test_one_bad_item_rejects_whole_order(self, conn):
        with pytest.raises(OrderError):
            create_order(conn, [{"product_id": RICE, "quantity": 1},
                                {"product_id": EGGS, "quantity": -1}])
        assert count_orders(conn) == 0

    @pytest.mark.parametrize("product_id", BAD_IDS)
    def test_bad_product_id(self, conn, product_id):
        with pytest.raises(OrderError, match="product_id"):
            create_order(conn, [{"product_id": product_id, "quantity": 1}])

    def test_unknown_product_leaves_no_rows(self, conn):
        with pytest.raises(OrderError, match="No product"):
            create_order(conn, [{"product_id": RICE, "quantity": 1},
                                {"product_id": 999, "quantity": 1}])
        assert count_orders(conn) == 0
        assert conn.execute("SELECT COUNT(*) FROM order_items").fetchone()[0] == 0

    def test_not_enough_stock(self, conn):
        with pytest.raises(OrderError, match="Only 10 of Ghee"):
            create_order(conn, [{"product_id": GHEE, "quantity": 11}])
        assert count_orders(conn) == 0

    def test_out_of_stock_product(self, conn):
        with pytest.raises(OrderError, match="Only 0 of Salt"):
            create_order(conn, [{"product_id": SALT, "quantity": 1}])

    def test_customer_name_must_be_text(self, conn):
        with pytest.raises(OrderError, match="customer_name"):
            create_order(conn, [{"product_id": RICE, "quantity": 1}], customer_name=5)


# ---------- get_order_status ----------

class TestGetOrderStatus:
    def test_returns_order(self, conn):
        order_id = create_order(conn, [{"product_id": CHILLI, "quantity": 2}])["order_id"]
        status = get_order_status(conn, order_id)
        assert status["order_id"] == order_id
        assert status["status"] == "draft"
        assert status["total"] == 560
        assert status["items"][0]["line_total"] == 560

    def test_shows_status_changes(self, conn):
        order_id = create_order(conn, [{"product_id": RICE, "quantity": 1}])["order_id"]
        confirm_order(conn, order_id)
        assert get_order_status(conn, order_id)["status"] == "confirmed"

    def test_unknown_order(self, conn):
        with pytest.raises(OrderError, match="No order"):
            get_order_status(conn, 999)

    @pytest.mark.parametrize("order_id", BAD_IDS)
    def test_bad_order_id(self, conn, order_id):
        with pytest.raises(OrderError, match="order_id"):
            get_order_status(conn, order_id)


# ---------- confirm_order ----------

class TestConfirmOrder:
    def test_small_order_confirmed_and_stock_reduced(self, conn):
        order = place(conn, [{"product_id": RICE, "quantity": 2},
                             {"product_id": EGGS, "quantity": 3}])
        assert order["status"] == "confirmed"
        assert stock_of(conn, RICE) == 48
        assert stock_of(conn, EGGS) == 27

    def test_exactly_10000_is_confirmed(self, conn):
        order = place(conn, [{"product_id": POTATOES, "quantity": 100}])   # 100 x 100
        assert order["total"] == 10_000
        assert order["status"] == "confirmed"

    def test_above_10000_needs_approval_and_reserves_stock(self, conn):
        order = place(conn, [{"product_id": GHEE, "quantity": 4}])   # 10,400
        assert order["total"] == 10_400
        assert order["status"] == "pending_approval"
        assert stock_of(conn, GHEE) == 6

    def test_just_above_10000(self, conn):
        order = place(conn, [{"product_id": POTATOES, "quantity": 99},   # 9,900
                             {"product_id": ONIONS, "quantity": 1}])    # + 120
        assert order["total"] == 10_020
        assert order["status"] == "pending_approval"

    def test_cannot_confirm_twice(self, conn):
        order_id = place(conn, [{"product_id": RICE, "quantity": 5}])["order_id"]
        with pytest.raises(OrderError, match="only a draft"):
            confirm_order(conn, order_id)
        assert stock_of(conn, RICE) == 45   # reduced once, not twice

    def test_cannot_confirm_pending_order(self, conn):
        order_id = place(conn, [{"product_id": GHEE, "quantity": 4}])["order_id"]
        with pytest.raises(OrderError, match="only a draft"):
            confirm_order(conn, order_id)

    def test_rechecks_stock_and_changes_nothing_if_short(self, conn):
        # Draft A is made while 10 ghee are in stock...
        draft_a = create_order(conn, [{"product_id": RICE, "quantity": 10},
                                      {"product_id": GHEE, "quantity": 5}])
        # ...then order B takes 8 ghee, leaving 2
        place(conn, [{"product_id": GHEE, "quantity": 8}])
        assert stock_of(conn, GHEE) == 2

        with pytest.raises(OrderError, match="Only 2 of Ghee left"):
            confirm_order(conn, draft_a["order_id"])

        # All or nothing: rice was not reduced either, and A is still a draft
        assert stock_of(conn, RICE) == 50
        assert stock_of(conn, GHEE) == 2
        assert get_order_status(conn, draft_a["order_id"])["status"] == "draft"

    def test_can_use_all_remaining_stock(self, conn):
        place(conn, [{"product_id": EGGS, "quantity": 30}])
        assert stock_of(conn, EGGS) == 0

    def test_unknown_order(self, conn):
        with pytest.raises(OrderError, match="No order"):
            confirm_order(conn, 999)

    @pytest.mark.parametrize("order_id", BAD_IDS)
    def test_bad_order_id(self, conn, order_id):
        with pytest.raises(OrderError, match="order_id"):
            confirm_order(conn, order_id)


# ---------- approve_order ----------

class TestApproveOrder:
    def test_approve_pending(self, conn):
        order_id = place(conn, [{"product_id": GHEE, "quantity": 4}])["order_id"]
        assert approve_order(conn, order_id)["status"] == "confirmed"
        assert stock_of(conn, GHEE) == 6   # stays reserved, not reduced again

    def test_cannot_approve_draft(self, conn):
        order_id = create_order(conn, [{"product_id": GHEE, "quantity": 4}])["order_id"]
        with pytest.raises(OrderError, match="only pending_approval"):
            approve_order(conn, order_id)
        assert get_order_status(conn, order_id)["status"] == "draft"

    def test_cannot_approve_confirmed_or_twice(self, conn):
        small = place(conn, [{"product_id": RICE, "quantity": 1}])["order_id"]
        with pytest.raises(OrderError):
            approve_order(conn, small)
        big = place(conn, [{"product_id": GHEE, "quantity": 4}])["order_id"]
        approve_order(conn, big)
        with pytest.raises(OrderError):
            approve_order(conn, big)

    def test_cannot_approve_rejected(self, conn):
        order_id = place(conn, [{"product_id": GHEE, "quantity": 4}])["order_id"]
        reject_order(conn, order_id)
        with pytest.raises(OrderError):
            approve_order(conn, order_id)

    def test_unknown_order(self, conn):
        with pytest.raises(OrderError, match="No order"):
            approve_order(conn, 999)

    @pytest.mark.parametrize("order_id", BAD_IDS)
    def test_bad_order_id(self, conn, order_id):
        with pytest.raises(OrderError, match="order_id"):
            approve_order(conn, order_id)


# ---------- reject_order ----------

class TestRejectOrder:
    def test_reject_restores_stock(self, conn):
        order_id = place(conn, [{"product_id": GHEE, "quantity": 4},
                                {"product_id": RICE, "quantity": 2}])["order_id"]
        assert stock_of(conn, GHEE) == 6
        assert reject_order(conn, order_id)["status"] == "rejected"
        assert stock_of(conn, GHEE) == 10
        assert stock_of(conn, RICE) == 50

    def test_cannot_reject_twice(self, conn):
        order_id = place(conn, [{"product_id": GHEE, "quantity": 4}])["order_id"]
        reject_order(conn, order_id)
        with pytest.raises(OrderError, match="only pending_approval"):
            reject_order(conn, order_id)
        assert stock_of(conn, GHEE) == 10   # restored once, not twice

    def test_cannot_reject_draft(self, conn):
        order_id = create_order(conn, [{"product_id": GHEE, "quantity": 4}])["order_id"]
        with pytest.raises(OrderError):
            reject_order(conn, order_id)
        assert stock_of(conn, GHEE) == 10

    def test_cannot_reject_confirmed(self, conn):
        order_id = place(conn, [{"product_id": RICE, "quantity": 2}])["order_id"]
        with pytest.raises(OrderError):
            reject_order(conn, order_id)
        assert stock_of(conn, RICE) == 48   # nothing given back

    def test_unknown_order(self, conn):
        with pytest.raises(OrderError, match="No order"):
            reject_order(conn, 999)

    @pytest.mark.parametrize("order_id", BAD_IDS)
    def test_bad_order_id(self, conn, order_id):
        with pytest.raises(OrderError, match="order_id"):
            reject_order(conn, order_id)


# ---------- what the model can reach (rule 2) ----------

class TestModelTools:
    def test_model_gets_only_the_four_safe_tools(self):
        assert set(MODEL_TOOLS) == {"search_products", "check_stock", "create_order", "get_order_status"}

    @pytest.mark.parametrize("name", ["confirm_order", "approve_order", "reject_order"])
    def test_status_changing_functions_not_exposed(self, name):
        assert name not in MODEL_TOOLS
        assert all(f.__name__ != name for f in MODEL_TOOLS.values())

    def test_model_tools_can_only_make_drafts(self, conn):
        # Using every model tool still leaves the order as a draft with stock untouched
        tools = MODEL_TOOLS
        product = tools["search_products"](conn, ["eggs"])["eggs"][0]
        assert tools["check_stock"](conn, product["id"], 2)["in_stock"]
        order = tools["create_order"](conn, [{"product_id": product["id"], "quantity": 2}])
        assert tools["get_order_status"](conn, order["order_id"])["status"] == "draft"
        assert stock_of(conn, EGGS) == 30


# ---------- cancel_order ----------

class TestCancelOrder:
    def test_cancel_draft(self, conn):
        order_id = create_order(conn, [{"product_id": RICE, "quantity": 2}])["order_id"]
        assert cancel_order(conn, order_id)["status"] == "cancelled"
        assert stock_of(conn, RICE) == 50   # a draft never held stock

    @pytest.mark.parametrize("items", [
        [{"product_id": RICE, "quantity": 1}],    # becomes confirmed
        [{"product_id": GHEE, "quantity": 4}],    # becomes pending_approval
    ])
    def test_cannot_cancel_placed_order(self, conn, items):
        order_id = place(conn, items)["order_id"]
        with pytest.raises(OrderError, match="only a draft"):
            cancel_order(conn, order_id)

    def test_cannot_cancel_twice_or_confirm_after(self, conn):
        order_id = create_order(conn, [{"product_id": RICE, "quantity": 1}])["order_id"]
        cancel_order(conn, order_id)
        with pytest.raises(OrderError):
            cancel_order(conn, order_id)
        with pytest.raises(OrderError):
            confirm_order(conn, order_id)
        assert stock_of(conn, RICE) == 50

    def test_unknown_order(self, conn):
        with pytest.raises(OrderError, match="No order"):
            cancel_order(conn, 999)


# ---------- list_orders / list_products ----------

class TestOwnerLists:
    def test_list_orders_newest_first_and_by_status(self, conn):
        small = place(conn, [{"product_id": RICE, "quantity": 1}])["order_id"]
        big = place(conn, [{"product_id": GHEE, "quantity": 4}])["order_id"]
        draft = create_order(conn, [{"product_id": EGGS, "quantity": 1}])["order_id"]
        assert [o["order_id"] for o in list_orders(conn)] == [draft, big, small]
        assert [o["order_id"] for o in list_orders(conn, "pending_approval")] == [big]
        assert list_orders(conn, "rejected") == []

    def test_list_products_shows_current_stock(self, conn):
        place(conn, [{"product_id": RICE, "quantity": 5}])
        rice = next(p for p in list_products(conn) if p["id"] == RICE)
        assert rice == {"id": RICE, "name": "Basmati Rice", "aliases": "rice,basmati",
                        "unit": "1 kg", "price": 450, "stock": 45}

    def test_status_has_created_at(self, conn):
        order = create_order(conn, [{"product_id": RICE, "quantity": 1}])
        assert order["created_at"]


# ---------- sales_summary (owner dashboard) ----------

class TestSalesSummary:
    def test_empty_day(self, conn):
        assert sales_summary(conn) == {"orders": 0, "revenue": 0, "average": 0, "best_seller": None}

    def test_counts_only_confirmed_orders(self, conn):
        place(conn, [{"product_id": RICE, "quantity": 2}])                        # 900, confirmed
        place(conn, [{"product_id": EGGS, "quantity": 3}, {"product_id": RICE, "quantity": 1}])  # 1590
        place(conn, [{"product_id": GHEE, "quantity": 4}])                        # pending: not a sale
        create_order(conn, [{"product_id": ONIONS, "quantity": 9}])               # draft: not a sale
        summary = sales_summary(conn)
        assert summary == {"orders": 2, "revenue": 2490, "average": 1245, "best_seller": "Basmati Rice"}

    def test_orders_from_another_day_are_not_counted(self, conn):
        place(conn, [{"product_id": RICE, "quantity": 2}])
        conn.execute("UPDATE orders SET created_at = datetime('now', '-3 days')")
        assert sales_summary(conn)["orders"] == 0


# ---------- restock (owner only) ----------

class TestRestock:
    def test_adds_to_stock(self, conn):
        assert restock(conn, RICE, 25)["stock"] == 75
        assert restock(conn, RICE, 5)["stock"] == 80

    def test_sold_out_product_can_be_sold_again(self, conn):
        restock(conn, SALT, 12)
        assert check_stock(conn, SALT, 12)["in_stock"] is True
        assert create_order(conn, [{"product_id": SALT, "quantity": 2}])["total"] == 120

    @pytest.mark.parametrize("quantity", BAD_QUANTITIES)
    def test_bad_quantity(self, conn, quantity):
        with pytest.raises(OrderError, match="quantity"):
            restock(conn, RICE, quantity)
        assert stock_of(conn, RICE) == 50

    def test_too_large_is_rejected(self, conn):
        with pytest.raises(OrderError, match="at most 10,000"):
            restock(conn, RICE, 10_001)
        assert restock(conn, RICE, 10_000)["stock"] == 10_050   # the limit itself is allowed

    def test_unknown_product(self, conn):
        with pytest.raises(OrderError, match="No product"):
            restock(conn, 999, 5)

    @pytest.mark.parametrize("product_id", BAD_IDS)
    def test_bad_product_id(self, conn, product_id):
        with pytest.raises(OrderError, match="product_id"):
            restock(conn, product_id, 5)

    def test_not_available_to_the_model(self):
        assert "restock" not in MODEL_TOOLS
        assert all(f.__name__ != "restock" for f in MODEL_TOOLS.values())
