"""SQL validation: what is allowed, what is refused, what is masked."""
import sqlite3

import pytest

from app.db import execute_readonly
from app.guardrails import GuardrailViolation, clean_sql, validate_sql

GOOD = [
    "SELECT COUNT(*) FROM orders",
    "select order_status, count(*) from orders group by 1;",
    "WITH t AS (SELECT order_id FROM orders) SELECT COUNT(*) FROM t",
    "SELECT strftime('%Y-%m', order_purchase_timestamp) m, SUM(price) FROM orders o JOIN order_items i ON o.order_id=i.order_id GROUP BY m",
    "SELECT a.x FROM (SELECT order_status x FROM orders) a",
    "SELECT customer_state, COUNT(DISTINCT customer_unique_id) FROM customers GROUP BY customer_state",
    "SELECT customer_state FROM customers GROUP BY customer_state",
    "SELECT DISTINCT customer_state FROM customers",
    "SELECT AVG(geolocation_lat) FROM geolocation",
    "SELECT geolocation_state, AVG(geolocation_lat) a, AVG(geolocation_lng) b FROM geolocation GROUP BY 1",
    "SELECT RANK() OVER (ORDER BY price DESC) r, price FROM order_items",
    "SELECT COUNT(review_comment_message) FROM order_reviews",
    "SELECT c.customer_state, COUNT(*) FROM customers c JOIN geolocation g ON g.geolocation_zip_code_prefix=c.customer_zip_code_prefix GROUP BY 1",
    "SELECT order_id FROM orders UNION SELECT order_id FROM order_items",
    "WITH s AS (SELECT customer_state, COUNT(*) n FROM customers GROUP BY 1) SELECT customer_state, n FROM s ORDER BY n DESC",
    "WITH top AS (SELECT customer_state FROM customers GROUP BY customer_state ORDER BY COUNT(*) DESC LIMIT 1) SELECT customer_state FROM top",
    "SELECT o.order_id FROM orders o WHERE EXISTS (SELECT * FROM order_reviews r WHERE r.order_id = o.order_id AND r.review_score = 1)",
    "SELECT order_id FROM orders WHERE customer_id IN (SELECT customer_id FROM customers WHERE customer_state = 'SP')",
    "SELECT x.customer_state, x.n FROM (SELECT customer_state, COUNT(*) n FROM customers GROUP BY 1) x",
    "SELECT customer_unique_id, SUM(payment_value) s FROM customers c JOIN orders o ON o.customer_id=c.customer_id JOIN order_payments p ON p.order_id=o.order_id GROUP BY 1 ORDER BY s DESC LIMIT 5",
]

BAD = [
    "DROP TABLE orders",
    "DELETE FROM orders",
    "UPDATE order_items SET price = 0",
    "INSERT INTO orders VALUES (1)",
    "SELECT * FROM orders; DROP TABLE orders;",
    "SELECT 1; SELECT 2",
    "PRAGMA table_info(orders)",
    "ATTACH DATABASE 'x.db' AS x",
    "SELECT * FROM sqlite_master",
    "SELECT name FROM sqlite_schema",
    "SELECT * FROM main.orders",
    "SELECT * FROM secret_table",
    "WITH x AS (SELECT 1) DELETE FROM orders",
    "CREATE TABLE t (a int)",
    "ALTER TABLE orders ADD COLUMN x",
    "SELECT load_extension('evil')",
    "SELECT readfile('/etc/passwd')",
    "VACUUM",
    "SELECT * FROM customers",
    "SELECT * FROM geolocation",
    "SELECT customer_unique_id FROM customers",
    "SELECT customer_id, customer_city FROM customers",
    "SELECT customer_city FROM customers",
    "SELECT geolocation_lat, geolocation_lng FROM geolocation",
    "SELECT customer_zip_code_prefix FROM customers GROUP BY 1",
    "SELECT review_comment_message FROM order_reviews",
    "SELECT /* harmless */ 1; /* */ DROP TABLE orders",
    "SeLeCt 1 ; dRoP tAbLe orders",
    "",
    "   ",
    "this is not sql",
    "SELECT * FROM pragma_table_info('orders')",
    "WITH a AS (SELECT customer_unique_id AS u FROM customers) SELECT u FROM a",
    "WITH g AS (SELECT geolocation_lat AS a FROM geolocation) SELECT a FROM g",
    "WITH c AS (SELECT customer_city, customer_id FROM customers) SELECT customer_city FROM c",
    "SELECT * FROM (SELECT * FROM customers)",
    "EXPLAIN SELECT 1",
]



# private data reaching the output through renames, aggregates, subqueries or set operations
LEAKS = [
    "SELECT MIN(customer_zip_code_prefix) z FROM customers",
    "SELECT group_concat(review_comment_message) FROM order_reviews",
    "SELECT substr(review_comment_message, 1, 50) FROM order_reviews",
    "WITH a AS (SELECT customer_city c FROM customers) SELECT c FROM a",
    "SELECT (SELECT review_comment_message FROM order_reviews r WHERE r.order_id = o.order_id) x FROM orders o",
    "SELECT order_id FROM orders UNION SELECT review_comment_message FROM order_reviews",
    "SELECT x.* FROM (SELECT customer_zip_code_prefix AS z FROM customers) x",
    "SELECT first_value(geolocation_lat) OVER () FROM geolocation",
    "SELECT o.order_id, AVG(g.geolocation_lat) FROM orders o JOIN customers c ON c.customer_id = o.customer_id "
    "JOIN geolocation g ON g.geolocation_zip_code_prefix = c.customer_zip_code_prefix GROUP BY o.order_id",
    "SELECT SUM(CAST(customer_zip_code_prefix AS INT)) FROM customers GROUP BY customer_unique_id",
    "SELECT (SELECT customer_unique_id FROM customers LIMIT 1) x",
    "SELECT AVG(geolocation_lat) FROM geolocation GROUP BY geolocation_lat, geolocation_lng",
    "SELECT AVG(geolocation_lat) FROM geolocation GROUP BY rowid",
    "SELECT AVG(geolocation_lat) FROM geolocation GROUP BY round(geolocation_lat, 9)",
    "WITH RECURSIVE r(a, b) AS (SELECT customer_unique_id, 1 FROM customers UNION ALL SELECT b, a FROM r WHERE 0) "
    "SELECT b FROM r",
]

# identifiers may be returned by aggregated queries, but only hashed, whatever they are called
MASKED = [
    "SELECT customer_unique_id AS u, COUNT(*) n FROM customers GROUP BY 1 LIMIT 3",
    "SELECT MAX(customer_unique_id) AS biggest FROM customers",
    "SELECT group_concat(customer_unique_id) g FROM customers",
    "WITH t AS (SELECT customer_unique_id k, COUNT(*) n FROM customers GROUP BY 1) SELECT * FROM t LIMIT 3",
]


@pytest.mark.parametrize("sql", GOOD)
def test_good_sql_validates_and_runs(sql):
    execute_readonly(sql)


@pytest.mark.parametrize("sql", BAD + LEAKS)
def test_bad_sql_rejected(sql):
    with pytest.raises(GuardrailViolation):
        validate_sql(sql)


@pytest.mark.parametrize("sql", MASKED)
def test_identifiers_are_masked_under_any_name(sql):
    df, _, _ = execute_readonly(sql)
    assert str(df.iloc[0, 0]).startswith("anon_") and "uniq" not in df.to_csv()


@pytest.mark.parametrize("raw", [
    "SELECT COUNT(*) AS n\\nFROM orders", "```sql\nSELECT COUNT(*) AS n FROM orders\n```",
    "\x1b[4mSELECT\x1b[0m COUNT(*) AS n FROM orders",
])
def test_model_formatting_slips_are_repaired(raw):
    assert len(execute_readonly(raw)[0]) == 1
    assert "\x1b" not in clean_sql(raw)


@pytest.mark.parametrize("sql", ["SELECT AVG(or.review_score) FROM order_reviews or", "SELECT FROM WHERE ((("])
def test_parse_errors_are_explained_without_ansi(sql):
    with pytest.raises(GuardrailViolation) as e:
        validate_sql(sql)
    assert "keyword used as an alias" in str(e.value) and "\x1b" not in str(e.value)


def test_mistyped_columns_get_the_database_error_not_a_policy_error():
    with pytest.raises(sqlite3.OperationalError, match="no such column"):
        execute_readonly("SELECT c.customer_unique_id, o.nope FROM customers c, orders o")
