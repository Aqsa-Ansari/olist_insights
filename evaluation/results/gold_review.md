# Gold SQL review

Check each result looks sensible, then mark it verified.

## Q01 (simple): How many orders are there in total?

```sql
SELECT COUNT(*) AS total_orders FROM orders
```

Rows: 1. First rows:

```
 total_orders
        99441
```


- [ ] verified

## Q02 (simple): How many orders have been delivered?

```sql
SELECT COUNT(*) AS delivered_orders FROM orders WHERE order_status = 'delivered'
```

Rows: 1. First rows:

```
 delivered_orders
            96478
```


- [ ] verified

## Q03 (simple): How many payments were made with each payment type?

```sql
SELECT payment_type, COUNT(*) AS payments FROM order_payments GROUP BY payment_type
```

Rows: 5. First rows:

```
payment_type  payments
      boleto     19784
 credit_card     76795
  debit_card      1529
 not_defined         3
     voucher      5775
```


- [ ] verified

## Q04 (simple): Which 5 states have the most sellers, and how many sellers does each have?

```sql
SELECT seller_state, COUNT(*) AS sellers FROM sellers GROUP BY seller_state ORDER BY sellers DESC, seller_state ASC LIMIT 5
```

Rows: 5. First rows:

```
seller_state  sellers
          SP     1849
          PR      349
          MG      244
          SC      190
          RJ      171
```


- [ ] verified

## Q05 (join): What are the 5 product categories (in English) with the most items sold?

```sql
SELECT t.product_category_name_english AS category, COUNT(*) AS items_sold FROM order_items oi JOIN products p ON p.product_id = oi.product_id JOIN product_category_name_translation t ON t.product_category_name = p.product_category_name GROUP BY t.product_category_name_english ORDER BY items_sold DESC, category ASC LIMIT 5
```

Rows: 5. First rows:

```
             category  items_sold
       bed_bath_table       11115
        health_beauty        9670
       sports_leisure        8641
      furniture_decor        8334
computers_accessories        7827
```


- [ ] verified

## Q06 (join): What is the total revenue from delivered orders?

```sql
SELECT SUM(oi.price) AS revenue FROM order_items oi JOIN orders o ON o.order_id = oi.order_id WHERE o.order_status = 'delivered'
```

Rows: 1. First rows:

```
    revenue
13221498.11
```


- [ ] verified

## Q07 (join): Which 5 sellers generated the most revenue?

```sql
SELECT oi.seller_id, SUM(oi.price) AS revenue FROM order_items oi JOIN orders o ON o.order_id = oi.order_id WHERE o.order_status = 'delivered' GROUP BY oi.seller_id ORDER BY revenue DESC, oi.seller_id ASC LIMIT 5
```

Rows: 5. First rows:

```
                       seller_id   revenue
4869f7a5dfa277a7dca6462dcf3b52b2 226987.93
53243585a1d6dc2643021fd1853d8905 217940.44
4a3ca9315b744ce9f8e9374361493884 196882.12
fa1c13f2614d7b5c4749cbc52fecda94 190917.14
7c67e1448b00f6e969d365cea6b010ab 186570.05
```


- [ ] verified

## Q08 (join): Which 5 customer states have the lowest average review score on delivered orders?

```sql
SELECT c.customer_state, AVG(r.review_score) AS avg_review_score FROM orders o JOIN customers c ON c.customer_id = o.customer_id JOIN order_reviews r ON r.order_id = o.order_id WHERE o.order_status = 'delivered' GROUP BY c.customer_state ORDER BY avg_review_score ASC, c.customer_state ASC LIMIT 5
```

Rows: 5. First rows:

```
customer_state  avg_review_score
            MA          3.839385
            AL          3.841709
            RR          3.902439
            SE          3.907186
            PA          3.912673
```


- [ ] verified

## Q09 (complex): Which product categories (in English) have more than 1000 items sold and an average item price above 100? Show items sold and average price.

```sql
SELECT t.product_category_name_english AS category, COUNT(*) AS items_sold, AVG(oi.price) AS avg_price FROM order_items oi JOIN products p ON p.product_id = oi.product_id JOIN product_category_name_translation t ON t.product_category_name = p.product_category_name GROUP BY t.product_category_name_english HAVING COUNT(*) > 1000 AND AVG(oi.price) > 100
```

Rows: 14. First rows:

```
             category  items_sold  avg_price
                 auto        4235 139.957523
                 baby        3065 134.344173
computers_accessories        7827 116.513903
       consoles_games        1137 138.491838
           cool_stuff        3796 167.357969
         garden_tools        4347 111.630196
        health_beauty        9670 130.163531
  luggage_accessories        1092 128.598883
```


- [ ] verified

## Q10 (complex): For each month of 2017, what was the revenue, and how does each month rank by revenue (1 = highest)?

```sql
WITH m AS (SELECT strftime('%Y-%m', o.order_purchase_timestamp) AS month, SUM(oi.price) AS revenue FROM orders o JOIN order_items oi ON oi.order_id = o.order_id WHERE o.order_status = 'delivered' AND strftime('%Y', o.order_purchase_timestamp) = '2017' GROUP BY 1) SELECT month, revenue, RANK() OVER (ORDER BY revenue DESC) AS revenue_rank FROM m ORDER BY month
```

Rows: 12. First rows:

```
  month   revenue  revenue_rank
2017-01 111798.36            12
2017-02 234223.40            11
2017-03 359198.85             9
2017-04 340669.68            10
2017-05 489338.25             6
2017-06 421923.37             8
2017-07 481604.52             7
2017-08 554699.70             5
```


- [ ] verified

## Q11 (complex): What percentage of delivered orders arrived after the estimated delivery date?

```sql
SELECT 100.0 * SUM(CASE WHEN order_delivered_customer_date > order_estimated_delivery_date THEN 1 ELSE 0 END) / COUNT(*) AS late_pct FROM orders WHERE order_status = 'delivered' AND order_delivered_customer_date IS NOT NULL
```

Rows: 1. First rows:

```
 late_pct
 8.112367
```


- [ ] verified

## Q12 (complex): Which customer state has the most unique customers, and what is the average delivery time in days for delivered orders from that state?

```sql
WITH top AS (SELECT customer_state FROM customers GROUP BY customer_state ORDER BY COUNT(DISTINCT customer_unique_id) DESC, customer_state ASC LIMIT 1) SELECT c.customer_state, AVG(julianday(o.order_delivered_customer_date) - julianday(o.order_purchase_timestamp)) AS avg_delivery_days FROM orders o JOIN customers c ON c.customer_id = o.customer_id WHERE o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL AND c.customer_state = (SELECT customer_state FROM top) GROUP BY c.customer_state
```

Rows: 1. First rows:

```
customer_state  avg_delivery_days
            SP           8.761386
```


- [ ] verified

## Q13 (analysis): Show the monthly revenue for 2017 together with its month-over-month growth rate.

```sql
SELECT strftime('%Y-%m', o.order_purchase_timestamp) AS month, SUM(oi.price) AS revenue FROM orders o JOIN order_items oi ON oi.order_id = o.order_id WHERE o.order_status = 'delivered' AND strftime('%Y', o.order_purchase_timestamp) = '2017' GROUP BY 1 ORDER BY 1
```

Rows: 12. First rows:

```
  month   revenue
2017-01 111798.36
2017-02 234223.40
2017-03 359198.85
2017-04 340669.68
2017-05 489338.25
2017-06 421923.37
2017-07 481604.52
2017-08 554699.70
```


- [ ] verified

## Q14 (analysis): Is there a correlation between a customer state's average freight value per item and its average delivery time in days? Give the correlation coefficient.

```sql
SELECT c.customer_state, AVG(oi.freight_value) AS avg_freight, AVG(julianday(o.order_delivered_customer_date) - julianday(o.order_purchase_timestamp)) AS avg_delivery_days FROM orders o JOIN customers c ON c.customer_id = o.customer_id JOIN order_items oi ON oi.order_id = o.order_id WHERE o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL GROUP BY c.customer_state
```

Rows: 27. First rows:

```
customer_state  avg_freight  avg_delivery_days
            AC    40.047912          20.715550
            AL    35.870656          24.489142
            AM    33.310613          26.390967
            AP    34.160494          28.205960
            BA    26.487556          19.247618
            CE    32.734495          20.987465
            DF    21.072161          12.958993
            ES    22.028980          15.649066
```

Gold analysis value (correlation): 0.7887183397792709

- [ ] verified

## Q15 (analysis): Across product categories (in English), what is the 90th percentile of the average item price?

```sql
SELECT t.product_category_name_english AS category, AVG(oi.price) AS avg_price FROM order_items oi JOIN products p ON p.product_id = oi.product_id JOIN product_category_name_translation t ON t.product_category_name = p.product_category_name GROUP BY t.product_category_name_english
```

Rows: 71. First rows:

```
                  category  avg_price
agro_industry_and_commerce 342.124858
          air_conditioning 185.269226
                       art 115.802105
     arts_and_craftmanship  75.583750
                     audio 139.254121
                      auto 139.957523
                      baby 134.344173
            bed_bath_table  93.296327
```

Gold analysis value (percentile): 208.9923711340206

- [ ] verified
