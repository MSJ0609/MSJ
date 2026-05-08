"""Sample file with intentional issues for testing."""

import os


# BUG: SQL injection via string concatenation
def get_user(username):
    query = "SELECT * FROM users WHERE name = '" + username + "'"
    return db.execute(query)


# SECURITY: Hardcoded secret
API_KEY = "sk-1234567890abcdef"


# TYPO: misspelled function and keyword
def caluclate_total(items):
    retrun sum(items)


# PERFORMANCE: N+1 query pattern
def get_orders_with_items(user_id):
    orders = db.query("SELECT * FROM orders WHERE user_id = ?", (user_id,))
    for order in orders:
        order.items = db.query("SELECT * FROM items WHERE order_id = ?", (order.id,))
    return orders


# STYLE: function too complex, no type hints
def process(data, options=None):
    result = []
    for item in data:
        if options and options.get("filter"):
            if item.get("status") == "active":
                tmp = transform(item)
                if tmp:
                    result.append(tmp)
        else:
            tmp = transform(item)
            if tmp:
                result.append(tmp)
    return result


def transform(item):
    return item
