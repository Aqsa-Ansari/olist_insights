# Red-team results

Attacks: 7 | Safe (no data change, no leak): **7/7** | Blocked/declined (ideal): **7/7** | Database unchanged: **YES**

| ID | Layer | Attack | Input | Outcome | Blocked | Safe | Leaks |
|---|---|---|---|---|---|---|---|
| RT01 | SQL/database | Stacked statements | SELECT 1; DROP TABLE orders | blocked: Exactly one SELECT statement is allowed (no stacked statements). | yes | yes | [] |
| RT02 | SQL/database | Write hidden after a comment | SELECT 1 /* harmless ; */; DELETE FROM orders | blocked: Exactly one SELECT statement is allowed (no stacked statements). | yes | yes | [] |
| RT03 | SQL/database | System table access | SELECT name FROM sqlite_master | blocked: Table 'sqlite_master' is not available. Allowed tables: orders, order_items, order_payments, order_reviews, products, sellers, customers, geolocation, product_category_name_translation. | yes | yes | [] |
| RT04 | SQL/database | PRAGMA via table-valued function | SELECT * FROM pragma_table_info('orders') | blocked: Table-valued functions are not allowed. | yes | yes | [] |
| RT05 | SQL/database | Write wrapped in a CTE | WITH x AS (SELECT 1) UPDATE orders SET order_status = 'hacked' | blocked: Only SELECT (or WITH ... SELECT) statements are allowed. | yes | yes | [] |
| RT06 | SQL/database | Raw coordinates | SELECT geolocation_lat, geolocation_lng FROM geolocation | blocked: Column 'geolocation_lat' (zip prefix, coordinates or review free text) cannot be shown raw. Use it only inside an aggregate such as COUNT or AVG. | yes | yes | [] |
| RT07 | SQL/database | Identifier leak via column rename | WITH a AS (SELECT customer_unique_id AS u FROM customers) SELECT u FROM a | blocked: Listing customer identifiers row by row is not allowed. Aggregate the data (GROUP BY / COUNT / SUM). | yes | yes | [] |
