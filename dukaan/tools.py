"""The ONLY functions the model is allowed to call (rule 2).

confirm_order, approve_order and reject_order are deliberately left out:
placing, approving and rejecting orders happen outside the model.
The agent looks tools up in MODEL_TOOLS, so a name not listed here cannot run.

TOOL_SCHEMAS describes the same four tools to the model in the OpenAI format.
Note there is no "price" or "total" field anywhere: the model cannot send one.
"""

from dukaan.orders import OrderError, check_stock, create_order, get_order_status, search_products

MAX_QUERIES = 20


def search_many(conn, queries):
    """Search several products in ONE tool call, so a long order doesn't use up the
    tool call limit (and the API's rate limit) one product at a time."""
    if not isinstance(queries, list) or not 1 <= len(queries) <= MAX_QUERIES:
        raise OrderError(f"queries must be a list of 1 to {MAX_QUERIES} product names")
    return {query: search_products(conn, query) for query in queries}


MODEL_TOOLS = {
    "search_products": search_many,
    "check_stock": check_stock,
    "create_order": create_order,
    "get_order_status": get_order_status,
}


def _tool(name, description, properties, required):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
        },
    }


TOOL_SCHEMAS = [
    _tool(
        "search_products",
        "Find products by name or common synonym (e.g. 'rice', 'eggs'). Small typos are fine. "
        "Put EVERY product the customer mentioned in one call. "
        "Returns, for each name, matching products with id, name, unit, price (Rs) and stock.",
        {"queries": {"type": "array", "minItems": 1, "maxItems": MAX_QUERIES,
                     "items": {"type": "string"},
                     "description": "One entry per product, e.g. ['rice', 'eggs', 'milk']"}},
        ["queries"],
    ),
    _tool(
        "check_stock",
        "Check if a quantity of one product is available. Not needed before create_order, "
        "which checks stock itself.",
        {
            "product_id": {"type": "integer"},
            "quantity": {"type": "integer", "minimum": 1, "description": "Number of the product's units"},
        },
        ["product_id", "quantity"],
    ),
    _tool(
        "create_order",
        "Create a DRAFT order with the full list of items. This does not place the order; "
        "the customer must confirm it themselves. To change an order, call again with the full new list.",
        {
            "items": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "properties": {
                        "product_id": {"type": "integer"},
                        "quantity": {"type": "integer", "minimum": 1},
                    },
                    "required": ["product_id", "quantity"],
                    "additionalProperties": False,
                },
            },
            "customer_name": {"type": "string", "description": "Optional, only if the customer gave it"},
        },
        ["items"],
    ),
    _tool(
        "get_order_status",
        "Look up an order's status, items and total.",
        {"order_id": {"type": "integer"}},
        ["order_id"],
    ),
]
