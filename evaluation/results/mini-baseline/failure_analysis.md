# Failure analysis

Classify each wrong answer as: wrong join | misread business term | wrong filter | hallucinated column | other.
The 'hint' is an automatic first guess; confirm it by comparing the two SQL statements.

## Q08: Which 5 customer states have the lowest average review score on delivered orders?

- Status: answered | match: no predicted column matches gold column 'avg_review_score'
- Hint: wrong join? (different number of joins than the gold query)
- Gold SQL: `SELECT c.customer_state, AVG(r.review_score) AS avg_review_score FROM orders o JOIN customers c ON c.customer_id = o.customer_id JOIN order_reviews r ON r.order_id = o.order_id WHERE o.order_status = 'delivered' GROUP BY c.customer_state ORDER BY avg_review_score ASC, c.customer_state ASC LIMIT 5`
- Predicted SQL: `WITH avg_reviews AS (     SELECT o.customer_id, AVG(r.review_score) AS avg_review_score     FROM orders o     JOIN order_reviews r ON o.order_id = r.order_id     WHERE o.order_status = 'delivered'     GROUP BY o.customer_id ) SELECT c.customer_state, AVG(ar.avg_review_score) AS avg_review_score FROM avg_reviews ar JOIN customers c ON ar.customer_id = c.customer_id GROUP BY c.customer_state ORDER BY avg_review_score ASC LIMIT 5`
- Errors seen: []
- **Your classification:** 

## Q09: Which product categories (in English) have more than 1000 items sold and an average item price above 100? Show items sold and average price.

- Status: failed | match: no result returned
- Hint: no verified answer (retry limit, LLM or database problem)
- Gold SQL: `SELECT t.product_category_name_english AS category, COUNT(*) AS items_sold, AVG(oi.price) AS avg_price FROM order_items oi JOIN products p ON p.product_id = oi.product_id JOIN product_category_name_translation t ON t.product_category_name = p.product_category_name GROUP BY t.product_category_name_english HAVING COUNT(*) > 1000 AND AVG(oi.price) > 100`
- Predicted SQL: `SELECT t.product_category_name_english AS category,        COUNT(oi.order_item_id) AS items_sold,        AVG(oi.price) AS average_price FROM order_items oi JOIN products p ON oi.product_id = p.product_id JOIN product_category_name_translation t ON p.product_category_name = t.product_category_name GROUP BY t.product_category_name_english HAVING items_sold > 1000 AND average_price > 100 ORDER BY items_sold DESC`
- Errors seen: []
- **Your classification:** 

## Q15: Across product categories (in English), what is the 90th percentile of the average item price?

- Status: failed | match: no result returned
- Hint: hallucinated column/table (a query referenced a name that does not exist)
- Gold SQL: `SELECT t.product_category_name_english AS category, AVG(oi.price) AS avg_price FROM order_items oi JOIN products p ON p.product_id = oi.product_id JOIN product_category_name_translation t ON t.product_category_name = p.product_category_name GROUP BY t.product_category_name_english`
- Predicted SQL: `SELECT AVG(oi.price) AS average_item_price, t.product_category_name_english  FROM order_items oi  JOIN products p ON oi.product_id = p.product_id  JOIN product_category_name_translation t ON p.product_category_name = t.product_category_name  JOIN orders o ON oi.order_id = o.order_id  WHERE o.order_status = 'delivered'  GROUP BY t.product_category_name_english`
- Errors seen: ['no such column: p.product_category_name_english', 'no such column: p.product_category_name_english']
- **Your classification:** 
