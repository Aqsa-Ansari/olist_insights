from app.sql_hints import error_hint


def test_column_of_another_table():
    h = error_hint("no such column: p.product_category_name_english",
                   "SELECT p.product_category_name_english FROM products p")
    assert "alias 'p' refers to table 'products'" in h and "product_category_name_translation" in h


def test_typo_unknown_alias_and_table():
    assert "order_status" in error_hint("no such column: order_stat", "SELECT order_stat FROM orders")
    assert "not defined" in error_hint("no such column: zz.price", "SELECT zz.price FROM order_items")
    assert "orders" in error_hint("no such table: ordres", "SELECT 1 FROM ordres")
    assert error_hint("some other error", "SELECT 1") == ""
