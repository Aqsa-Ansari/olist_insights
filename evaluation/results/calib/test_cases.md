# Test cases (input / expected / observed / outcome)

Pick at least 5 of these for the report. Each is a real run.

## Q02 (simple)

- **Input:** How many orders have been delivered?
- **Expected:** Decision proceed; result rows equal gold SQL result. Gold SQL: `SELECT COUNT(*) AS delivered_orders FROM orders WHERE order_status = 'delivered'`. Gold rows (head): [{'delivered_orders': 96478}]
- **Observed:** Status answered; tools ['run_sql']; retries 0; SQL: `SELECT COUNT(*) AS delivered_orders_count FROM orders WHERE order_status = 'delivered'`; rows (head): [{'delivered_orders_count': 96478}]; answer: A total of 96,478 orders have been delivered.   Assumptions: Delivered orders refer to completed transactions within the specified timeframe.
- **Outcome:** PASS
- **Latency/tokens/cost:** 13.87s / 6333 / $0.00101

## Q05 (join)

- **Input:** What are the 5 product categories (in English) with the most items sold?
- **Expected:** Decision proceed; result rows equal gold SQL result. Gold SQL: `SELECT t.product_category_name_english AS category, COUNT(*) AS items_sold FROM order_items oi JOIN products p ON p.product_id = oi.product_id JOIN product_category_name_translation t ON t.product_category_name = p.product_category_name GROUP BY t.product_category_name_english ORDER BY items_sold DESC, category ASC LIMIT 5`. Gold rows (head): [{'category': 'bed_bath_table', 'items_sold': 11115}, {'category': 'health_beauty', 'items_sold': 9670}, {'category': 'sports_leisure', 'items_sold': 8641}, {'category': 'furniture_decor', 'items_sold': 8334}, {'category': 'computers_accessories', 'items_sold': 7827}]
- **Observed:** Status answered; tools ['lookup_data_dictionary', 'run_sql', 'create_chart']; retries 0; SQL: `SELECT t.product_category_name_english, COUNT(*) AS items_sold  FROM order_items oi  JOIN products p ON oi.product_id = p.product_id  JOIN product_category_name_translation t ON p.product_category_name = t.product_category_name  GROUP BY t.product_category_name_english  ORDER BY items_sold DESC  LIMIT 5`; rows (head): [{'product_category_name_english': 'bed_bath_table', 'items_sold': 11115}, {'product_category_name_english': 'health_beauty', 'items_sold': 9670}, {'product_category_name_english': 'sports_leisure', 'items_sold': 8641}, {'product_category_name_english': 'furniture_decor', 'items_sold': 8334}, {'p...; answer: The top 5 product categories with the most items sold are as follows: Bed, Bath & Table with 11,115 items sold, Health & Beauty with 9,670 items, Sports & Leisure with 8,641 items, Furniture & Decor with 8,334 items, and Computers & Accessories with 7,827 items.   Assumptions: The data covers ord...
- **Outcome:** PASS
- **Latency/tokens/cost:** 20.84s / 9441 / $0.001609

## Q06 (join)

- **Input:** What is the total revenue from delivered orders?
- **Expected:** Decision proceed; result rows equal gold SQL result. Gold SQL: `SELECT SUM(oi.price) AS revenue FROM order_items oi JOIN orders o ON o.order_id = oi.order_id WHERE o.order_status = 'delivered'`. Gold rows (head): [{'revenue': 13221498.11}]
- **Observed:** Status answered; tools ['lookup_data_dictionary', 'lookup_data_dictionary', 'lookup_data_dictionary', 'run_sql']; retries 0; SQL: `SELECT SUM(oi.price) AS total_revenue FROM orders o JOIN order_items oi ON o.order_id = oi.order_id WHERE o.order_status = 'delivered'`; rows (head): [{'total_revenue': 13221498.11}]; answer: The total revenue from delivered orders is approximately 13,221,498. This figure represents the income generated from all completed orders during the specified period.   Assumptions: Revenue refers to delivered orders only, and the data covers orders from September 2016 to October 2018.
- **Outcome:** PASS
- **Latency/tokens/cost:** 25.93s / 8717 / $0.001429
