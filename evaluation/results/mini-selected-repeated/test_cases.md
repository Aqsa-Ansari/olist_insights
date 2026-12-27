# Test cases (input / expected / observed / outcome)

Pick at least 5 of these for the report. Each is a real run.

## Q02 (simple)

- **Input:** How many orders have been delivered?
- **Expected:** Decision proceed; result rows equal gold SQL result. Gold SQL: `SELECT COUNT(*) AS delivered_orders FROM orders WHERE order_status = 'delivered'`. Gold rows (head): [{'delivered_orders': 96478}]
- **Observed:** Status answered; tools ['run_sql']; retries 0; SQL: `SELECT COUNT(*) AS delivered_orders_count FROM orders WHERE order_status = 'delivered'`; rows (head): [{'delivered_orders_count': 96478}]; answer: A total of 96,478 orders have been delivered.   Assumptions: Delivered orders refer to completed transactions within the specified date range.
- **Outcome:** PASS
- **Latency/tokens/cost:** 14.19s / 6475 / $0.001043

## Q05 (join)

- **Input:** What are the 5 product categories (in English) with the most items sold?
- **Expected:** Decision proceed; result rows equal gold SQL result. Gold SQL: `SELECT t.product_category_name_english AS category, COUNT(*) AS items_sold FROM order_items oi JOIN products p ON p.product_id = oi.product_id JOIN product_category_name_translation t ON t.product_category_name = p.product_category_name GROUP BY t.product_category_name_english ORDER BY items_sold DESC, category ASC LIMIT 5`. Gold rows (head): [{'category': 'bed_bath_table', 'items_sold': 11115}, {'category': 'health_beauty', 'items_sold': 9670}, {'category': 'sports_leisure', 'items_sold': 8641}, {'category': 'furniture_decor', 'items_sold': 8334}, {'category': 'computers_accessories', 'items_sold': 7827}]
- **Observed:** Status answered; tools ['lookup_data_dictionary', 'run_sql', 'create_chart']; retries 0; SQL: `SELECT t.product_category_name_english, COUNT(*) AS items_sold  FROM order_items oi  JOIN products p ON oi.product_id = p.product_id  JOIN product_category_name_translation t ON p.product_category_name = t.product_category_name  GROUP BY t.product_category_name_english  ORDER BY items_sold DESC  LIMIT 5`; rows (head): [{'product_category_name_english': 'bed_bath_table', 'items_sold': 11115}, {'product_category_name_english': 'health_beauty', 'items_sold': 9670}, {'product_category_name_english': 'sports_leisure', 'items_sold': 8641}, {'product_category_name_english': 'furniture_decor', 'items_sold': 8334}, {'p...; answer: The top 5 product categories with the most items sold are as follows: Bed, Bath & Table with 11,115 items sold, Health & Beauty with 9,670 items, Sports & Leisure with 8,641 items, Furniture & Decor with 8,334 items, and Computers & Accessories with 7,827 items.   Assumptions: The data covers ord...
- **Outcome:** PASS
- **Latency/tokens/cost:** 17.29s / 9609 / $0.001638

## Q06 (join)

- **Input:** What is the total revenue from delivered orders?
- **Expected:** Decision proceed; result rows equal gold SQL result. Gold SQL: `SELECT SUM(oi.price) AS revenue FROM order_items oi JOIN orders o ON o.order_id = oi.order_id WHERE o.order_status = 'delivered'`. Gold rows (head): [{'revenue': 13221498.11}]
- **Observed:** Status answered; tools ['lookup_data_dictionary', 'run_sql']; retries 0; SQL: `SELECT SUM(oi.price) AS total_revenue FROM orders o JOIN order_items oi ON o.order_id = oi.order_id WHERE o.order_status = 'delivered'`; rows (head): [{'total_revenue': 13221498.11}]; answer: The total revenue from delivered orders is approximately 13,221,498. This figure represents the income generated from all completed orders during the specified period.   Assumptions: Revenue refers to the total from delivered orders only.
- **Outcome:** PASS
- **Latency/tokens/cost:** 13.43s / 8469 / $0.001369

## Q10 (complex)

- **Input:** For each month of 2017, what was the revenue, and how does each month rank by revenue (1 = highest)?
- **Expected:** Decision proceed; result rows equal gold SQL result. Gold SQL: `WITH m AS (SELECT strftime('%Y-%m', o.order_purchase_timestamp) AS month, SUM(oi.price) AS revenue FROM orders o JOIN order_items oi ON oi.order_id = o.order_id WHERE o.order_status = 'delivered' AND strftime('%Y', o.order_purchase_timestamp) = '2017' GROUP BY 1) SELECT month, revenue, RANK() OVER (ORDER BY revenue DESC) AS revenue_rank FROM m ORDER BY month`. Gold rows (head): [{'month': '2017-01', 'revenue': 111798.36, 'revenue_rank': 12}, {'month': '2017-02', 'revenue': 234223.4, 'revenue_rank': 11}, {'month': '2017-03', 'revenue': 359198.85, 'revenue_rank': 9}, {'month': '2017-04', 'revenue': 340669.68, 'revenue_rank': 10}, {'month': '2017-05', 'revenue': 489338.25,...
- **Observed:** Status answered; tools ['lookup_data_dictionary', 'lookup_data_dictionary', 'run_sql', 'create_chart', 'create_chart']; retries 0; SQL: `SELECT strftime('%Y-%m', o.order_purchase_timestamp) AS month,         SUM(oi.price) AS revenue,         RANK() OVER (ORDER BY SUM(oi.price) DESC) AS revenue_rank  FROM orders o  JOIN order_items oi ON o.order_id = oi.order_id  WHERE o.order_status = 'delivered'  AND strftime('%Y', o.order_purchase_timestamp) = '2017'  GROUP BY month  ORDER BY revenue DESC`; rows (head): [{'month': '2017-11', 'revenue': 987765.37, 'revenue_rank': 1}, {'month': '2017-12', 'revenue': 726033.1900000001, 'revenue_rank': 2}, {'month': '2017-10', 'revenue': 648247.65, 'revenue_rank': 3}, {'month': '2017-09', 'revenue': 607399.67, 'revenue_rank': 4}, {'month': '2017-08', 'revenue': 5546...; answer: In 2017, the highest revenue was in November at approximately 987,765, followed by December with about 726,033. October ranked third with around 648,248. The lowest revenue was in January at about 111,798.   Assumptions: Revenue refers to delivered orders and item price only, and all dates are fr...
- **Outcome:** PASS
- **Latency/tokens/cost:** 22.48s / 10657 / $0.001927
