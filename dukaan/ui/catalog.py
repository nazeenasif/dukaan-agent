"""How products look in the shop grid: an emoji and a category for each product name.

Presentation only; prices and stock always come from the database.
Products not listed here still show, with a default emoji under "Other".
"""

CATEGORIES = ["All", "Rice & Flour", "Oil & Ghee", "Lentils & Beans", "Spices & Tea",
              "Dairy, Eggs & Bread", "Vegetables"]

LOOK = {
    "Basmati Rice": ("🍚", "Rice & Flour"),
    "Wheat Flour": ("🌾", "Rice & Flour"),
    "Sugar": ("🍬", "Spices & Tea"),
    "Cooking Oil": ("🫒", "Oil & Ghee"),
    "Ghee": ("🧈", "Oil & Ghee"),
    "Milk": ("🥛", "Dairy, Eggs & Bread"),
    "Yogurt": ("🥣", "Dairy, Eggs & Bread"),
    "Eggs": ("🥚", "Dairy, Eggs & Bread"),
    "Bread": ("🍞", "Dairy, Eggs & Bread"),
    "Black Tea": ("🍵", "Spices & Tea"),
    "Red Lentils": ("🫘", "Lentils & Beans"),
    "Chickpeas": ("🫘", "Lentils & Beans"),
    "Salt": ("🧂", "Spices & Tea"),
    "Red Chilli Powder": ("🌶️", "Spices & Tea"),
    "Turmeric Powder": ("🟡", "Spices & Tea"),
    "Onions": ("🧅", "Vegetables"),
    "Tomatoes": ("🍅", "Vegetables"),
    "Potatoes": ("🥔", "Vegetables"),
    "Garlic": ("🧄", "Vegetables"),
    "Ginger": ("🫚", "Vegetables"),
}


def look(name):
    return LOOK.get(name, ("🛍️", "Other"))
