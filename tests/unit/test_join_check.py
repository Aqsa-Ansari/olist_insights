import pytest

from app.join_check import fanout_problem


@pytest.mark.parametrize("sql", [
    "SELECT oi.seller_id, SUM(p.payment_value) FROM order_items oi JOIN order_payments p ON p.order_id = oi.order_id GROUP BY 1",
    # pre-aggregating the payments does not help: they are still repeated once per item
    "SELECT oi.seller_id, SUM(op.v) FROM order_items oi JOIN (SELECT order_id, SUM(payment_value) v FROM order_payments "
    "GROUP BY order_id) op ON op.order_id = oi.order_id GROUP BY 1",
    "SELECT COUNT(*) FROM order_items oi JOIN order_reviews r ON r.order_id = oi.order_id",
    "SELECT SUM(oi.price) FROM order_items oi JOIN order_payments p USING (order_id)",
    "SELECT COUNT(o.order_id) FROM orders o JOIN order_items oi ON oi.order_id = o.order_id",
])
def test_double_counting_is_detected(sql):
    assert fanout_problem(sql)


@pytest.mark.parametrize("sql", [
    "SELECT SUM(price) FROM order_items",
    "SELECT SUM(oi.price) FROM orders o JOIN order_items oi ON oi.order_id = o.order_id",
    "SELECT COUNT(DISTINCT o.order_id) FROM orders o JOIN order_items oi ON oi.order_id = o.order_id",
    "SELECT AVG(r.review_score) FROM order_reviews r JOIN order_items oi ON oi.order_id = r.order_id",
    "SELECT SUM(a.p), SUM(b.v) FROM (SELECT order_id, SUM(price) p FROM order_items GROUP BY order_id) a "
    "JOIN (SELECT order_id, SUM(payment_value) v FROM order_payments GROUP BY order_id) b ON a.order_id = b.order_id",
    "not sql at all (",
])
def test_safe_queries_pass(sql):
    assert not fanout_problem(sql)
