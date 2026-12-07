"""Schema overview and business glossary shown to the agents (kept short to save tokens)."""
from __future__ import annotations

SCHEMA_OVERVIEW = """\
Olist Brazilian e-commerce database (SQLite). Dates are TEXT 'YYYY-MM-DD HH:MM:SS' (use strftime / julianday).
Data covers roughly 2016-09 to 2018-10; almost all orders are in 2017-2018.
Tables and keys:
- orders(order_id PK, customer_id, order_status, order_purchase_timestamp, order_approved_at,
  order_delivered_carrier_date, order_delivered_customer_date, order_estimated_delivery_date)
  statuses: delivered, shipped, canceled, unavailable, invoiced, processing, created, approved
- order_items(order_id, order_item_id, product_id, seller_id, shipping_limit_date, price, freight_value)
  one row per item unit sold; join to orders on order_id
- order_payments(order_id, payment_sequential, payment_type, payment_installments, payment_value)
  several rows per order are possible (split payments)
- order_reviews(review_id, order_id, review_score 1-5, review_comment_title, review_comment_message,
  review_creation_date, review_answer_timestamp)  an order can have several reviews; comment text is private
- products(product_id, product_category_name [Portuguese], product_name_lenght [sic], product_description_lenght [sic],
  product_photos_qty, product_weight_g, product_length_cm, product_height_cm, product_width_cm)
- product_category_name_translation(product_category_name, product_category_name_english)
- sellers(seller_id, seller_zip_code_prefix, seller_city, seller_state)
- customers(customer_id, customer_unique_id, customer_zip_code_prefix, customer_city, customer_state)
  customer_id is per order; customer_unique_id identifies the real person
- geolocation(geolocation_zip_code_prefix, geolocation_lat, geolocation_lng, geolocation_city, geolocation_state)
  many rows per zip prefix; aggregate-only
Join paths: orders.customer_id=customers.customer_id; orders.order_id=order_items.order_id;
order_items.product_id=products.product_id; products.product_category_name=product_category_name_translation.product_category_name;
order_items.seller_id=sellers.seller_id; orders.order_id=order_payments.order_id; orders.order_id=order_reviews.order_id.
Join warning: joining order_items with order_payments or order_reviews multiplies rows; aggregate each separately first.
"""

TABLE_NOTES = {
    "orders": "One row per order with status and lifecycle timestamps.",
    "order_items": "One row per item in an order (price and freight per item).",
    "order_payments": "Payments per order (type, installments, value).",
    "order_reviews": "Customer review scores per order (comment text is excluded for privacy).",
    "products": "Product attributes and Portuguese category name.",
    "product_category_name_translation": "Maps Portuguese category names to English.",
    "sellers": "Seller location (city/state).",
    "customers": "Customer location. Identifiers are masked; location only in aggregates.",
    "geolocation": "Zip-prefix coordinates. Aggregate-only; raw coordinates and zip prefixes are blocked.",
}

SAMPLEABLE_TABLES = {"orders", "order_items", "order_payments", "products",
                     "product_category_name_translation", "sellers"}

# term keywords -> definition
GLOSSARY: list[tuple[tuple[str, ...], str]] = [
    (("revenue", "sales", "turnover", "gmv", "sold value", "total sales"),
     "Revenue = SUM(order_items.price) over orders whose order_status = 'delivered' (freight NOT included), "
     "unless the user asks for another definition. Payment totals come from order_payments.payment_value instead."),
    (("freight", "shipping cost", "shipping fee", "delivery fee"),
     "Freight = order_items.freight_value per item. Average freight 'per item' averages order_items rows."),
    (("items sold", "units sold", "number of items", "quantity", "volume"),
     "Items sold = COUNT(*) of order_items rows (each row is one item unit)."),
    (("average order value", "aov", "order value", "basket", "order total"),
     "Average order value = SUM(order_items.price) / COUNT(DISTINCT order_id) over delivered orders, unless stated otherwise."),
    (("delivery time", "delivery days", "days to deliver", "shipping time", "time to deliver", "lead time"),
     "Delivery time (days) = julianday(order_delivered_customer_date) - julianday(order_purchase_timestamp), "
     "only for orders with order_status = 'delivered' and a non-null delivered date."),
    (("late", "delay", "delayed", "on time", "on-time", "overdue"),
     "Late delivery = order_delivered_customer_date > order_estimated_delivery_date (delivered orders with a delivered date only)."),
    (("review", "rating", "score", "satisfaction", "stars"),
     "Review score = order_reviews.review_score (1 to 5). An order may have several reviews; average over review rows unless told otherwise."),
    (("customer", "customers", "buyer", "unique customer", "repeat"),
     "customer_id changes per order; customer_unique_id is the real person. Count customers with COUNT(DISTINCT customer_unique_id). "
     "Identifiers are masked and cannot be listed row by row."),
    (("category", "categories", "product type"),
     "Categories are in Portuguese in products.product_category_name; use product_category_name_translation "
     "(product_category_name_english) and show English names. Some products have no category."),
    (("state", "region", "city", "location", "where"),
     "customer_state/customer_city = where the buyer lives; seller_state/seller_city = where the seller is. "
     "Location columns may only be shown in aggregated results."),
    (("month", "monthly", "year", "date", "period", "quarter", "time", "trend", "over time", "when"),
     "If the user names no period, use ALL dates (no date filter). Use order_purchase_timestamp as the order date. Month = strftime('%Y-%m', order_purchase_timestamp), year = strftime('%Y', ...). "
     "Data spans 2016-09 to 2018-10."),
    (("payment", "installment", "installments", "credit card", "boleto", "voucher", "debit"),
     "Payment types: credit_card, boleto, voucher, debit_card (and not_defined). payment_value is per payment row; installments in payment_installments."),
    (("canceled", "cancelled", "cancellation", "status", "delivered", "active", "valid order"),
     "order_status values: delivered, shipped, canceled, unavailable, invoiced, processing, created, approved. "
     "'Delivered orders' = order_status = 'delivered'."),
    (("growth", "growth rate", "month over month", "month-over-month", "change", "increase"),
     "Growth rate = percent change versus the previous period: (current - previous) / previous * 100. Report it as a percentage."),
    (("rank", "ranking", "top", "highest", "lowest", "best", "worst", "most", "least"),
     "Rankings and top-N lists sort highest first (descending); 'lowest' sorts ascending. Rank 1 = highest value. Break ties by name."),
    (("seller", "sellers", "merchant", "vendor"),
     "sellers table holds seller location; seller performance comes from order_items grouped by seller_id."),
]


def lookup_term(term: str) -> str:
    t = (term or "").lower().strip()
    if not t:
        return "Provide a business term such as revenue, delivery time, late delivery, review score, category."
    hits = []
    for keys, definition in GLOSSARY:
        if any(k in t or t in k for k in keys):
            hits.append(definition)
    if not hits:
        return ("No glossary entry for that term. Use the schema and choose the most natural definition; "
                "state your assumption in the final answer.")
    return "\n".join(f"- {h}" for h in hits[:4])


# Short, non-negotiable rules injected directly into the Analyst and Validator prompts
KEY_RULES = """\
KEY DEFINITIONS (follow exactly):
- Revenue / sales = SUM(order_items.price) joined to orders WHERE order_status = 'delivered'. Freight is NOT included.
  NEVER compute revenue or sales from order_payments. Use order_payments only when the question is explicitly about payments,
  payment types, installments or amounts paid.
- Do not join order_payments or order_reviews to order_items when computing item-based metrics (it multiplies rows).
  Compute review metrics from order_reviews and payment metrics from order_payments separately.
- Items sold = COUNT(*) of order_items rows. Customers = COUNT(DISTINCT customer_unique_id).
- Delivery time (days) = julianday(order_delivered_customer_date) - julianday(order_purchase_timestamp), delivered orders only.
- Late delivery = order_delivered_customer_date > order_estimated_delivery_date.
- Review score = AVG(order_reviews.review_score) over review rows (several reviews per order is normal and acceptable).
- Categories: show English names via product_category_name_translation.
- Apply the delivered-orders filter for revenue/sales, delivery time and late delivery. Do NOT filter by order_status for items sold,
  average price, freight or review counts unless the user asks.
- No period named = all dates (no date filter). Rankings and top-N: highest first (use RANK() OVER for rank columns).
- Averages by group (state, category, seller...) are computed directly over the underlying rows. Never average values that were
  already averaged (no "average of averages") unless the user asks for it.
- Use short table aliases (o, oi, r, p, c, s, t). Never use an SQL keyword such as or, and, by, to, in, is, on, as as an alias.
"""
