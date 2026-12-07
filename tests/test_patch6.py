"""Patch 6: evidence-based validation, policy checks. Includes the three failures seen in real runs (from trace.log)."""
import json
import os

import pytest

os.environ["OLIST_LLM_BACKEND"] = "scripted"

from app.review import needs_delivered_filter, policy_check, verify_rejection  # noqa: E402
from app.pipeline import run_question  # noqa: E402
from tests import scripted_llm as sl  # noqa: E402
from tests.scripted_llm import final, react  # noqa: E402

# ---- the real SQL / questions from the manual benchmark traces
Q09 = "Which product categories (in English) have more than 1000 items sold and an average item price above 100? Show items sold and average price."
Q09_SQL = ("SELECT t.product_category_name_english AS category, COUNT(oi.order_item_id) AS items_sold, AVG(oi.price) AS average_price "
           "FROM order_items oi JOIN products p ON oi.product_id = p.product_id JOIN product_category_name_translation t "
           "ON p.product_category_name = t.product_category_name GROUP BY t.product_category_name_english "
           "HAVING items_sold > 1000 AND average_price > 100 ORDER BY items_sold DESC")
Q15 = "Across product categories (in English), what is the 90th percentile of the average item price?"
Q15_SQL_FILTERED = ("SELECT AVG(oi.price) AS average_item_price, t.product_category_name_english FROM order_items oi "
                    "JOIN products p ON oi.product_id = p.product_id JOIN product_category_name_translation t ON p.product_category_name = t.product_category_name "
                    "JOIN orders o ON oi.order_id = o.order_id WHERE o.order_status = 'delivered' GROUP BY t.product_category_name_english")
Q15_SQL_OK = Q15_SQL_FILTERED.replace("JOIN orders o ON oi.order_id = o.order_id WHERE o.order_status = 'delivered' ", "")
TABLES_Q09 = ["order_items", "product_category_name_translation", "products"]


def test_q09_correct_sql_passes_policy_check():
    assert policy_check(Q09, Q09_SQL, TABLES_Q09) == ""


def test_q15_unneeded_delivered_filter_is_flagged_and_clean_sql_passes():
    assert "do NOT filter" in policy_check(Q15, Q15_SQL_FILTERED, ["order_items", "orders", "products", "product_category_name_translation"])
    assert policy_check(Q15, Q15_SQL_OK, TABLES_Q09) == ""


@pytest.mark.parametrize("question,sql,tables,expect", [
    ("What is the total revenue?", "SELECT SUM(price) FROM order_items", ["order_items"], "delivered"),
    ("What is the total revenue?", "SELECT SUM(payment_value) FROM order_payments", ["order_payments"], "order_payments"),
    ("What is the total revenue?", "SELECT SUM(oi.price) FROM order_items oi JOIN orders o ON o.order_id=oi.order_id WHERE o.order_status = 'delivered'", ["order_items", "orders"], ""),
    ("Total payment value by payment type", "SELECT payment_type, SUM(payment_value) FROM order_payments GROUP BY 1", ["order_payments"], ""),
    ("How many orders were canceled?", "SELECT COUNT(*) FROM orders WHERE order_status = 'canceled'", ["orders"], ""),
    ("How many orders per status?", "SELECT order_status, COUNT(*) FROM orders GROUP BY 1", ["orders"], ""),
    ("Delivered vs canceled orders", "SELECT order_status, COUNT(*) FROM orders GROUP BY 1", ["orders"], ""),
    ("What is the average delivery time in days?", "SELECT AVG(julianday(order_delivered_customer_date)-julianday(order_purchase_timestamp)) FROM orders", ["orders"], "delivered"),
    ("How many orders are there?", "SELECT COUNT(*) FROM orders", ["orders"], ""),
])
def test_policy_check_cases(question, sql, tables, expect):
    out = policy_check(question, sql, tables)
    assert (expect in out) if expect else out == ""


def test_hallucinated_objections_from_q09_are_ignored():
    for fb, rule in [("The query should only apply the order_status filter for revenue.", "OTHER"),
                     ("The query does not apply the delivered-orders filter.", "MISSING_DELIVERED_FILTER"),
                     ("The query joins order_items with order_payments, causing row multiplication.", "FANOUT")]:
        ok, why, _ = verify_rejection({"verdict": "reject", "rule": rule, "evidence": "", "feedback": fb}, Q09, Q09_SQL,
                                      TABLES_Q09, False, False, False, False)
        assert not ok, (rule, why)


def test_q15_objection_about_percentile_is_ignored_when_tool_ran():
    obj = {"verdict": "reject", "rule": "OTHER", "evidence": "SELECT AVG(oi.price) AS average_item_price",
           "feedback": "The SQL does not calculate the 90th percentile as requested."}
    ok, why, _ = verify_rejection(obj, Q15, Q15_SQL_OK, TABLES_Q09, False, False, True, False)
    assert not ok and "analysis" in why


def test_real_problems_are_still_caught():
    ok, _, _ = verify_rejection({"rule": "FANOUT", "feedback": "x"}, "revenue per seller", "SELECT 1", ["order_items", "order_payments"], False, False, False, False)
    assert ok
    ok, _, _ = verify_rejection({"rule": "WRONG_SORT_OR_LIMIT", "feedback": "x"}, "Top 5 states by sellers",
                                "SELECT seller_state, COUNT(*) FROM sellers GROUP BY 1", ["sellers"], False, False, False, False)
    assert ok
    ok, _, _ = verify_rejection({"rule": "EMPTY_OR_IMPLAUSIBLE", "feedback": "x"}, "orders per state", "SELECT 1", ["orders"], True, False, False, False)
    assert ok
    ok, _, _ = verify_rejection({"rule": "EMPTY_OR_IMPLAUSIBLE", "feedback": "x"}, "orders in 2030", "SELECT 1", ["orders"], True, False, False, False)
    assert not ok                                                   # an empty result is legitimate here


def test_other_objection_needs_verbatim_evidence_and_is_honoured_once():
    sql = "SELECT AVG(avg_score) FROM (SELECT AVG(review_score) AS avg_score FROM order_reviews GROUP BY order_id)"
    obj = {"rule": "OTHER", "evidence": "SELECT AVG(avg_score) FROM (SELECT AVG(review_score)", "feedback": "average of averages"}
    ok, _, used = verify_rejection(obj, "average review score", sql, ["order_reviews"], False, False, False, False)
    assert ok and used
    ok, _, _ = verify_rejection(obj, "average review score", sql, ["order_reviews"], False, False, False, True)   # second time: ignored
    assert not ok
    ok, _, _ = verify_rejection({**obj, "evidence": "invented fragment not in the sql"}, "average review score", sql, ["order_reviews"], False, False, False, False)
    assert not ok


def test_pipeline_q09_hallucinating_validator_no_longer_blocks_a_correct_answer():
    """Replays the real failure: correct SQL, validator rejects every time with invented reasons -> answered."""
    sql = "SELECT order_status AS category, COUNT(*) AS items_sold, AVG(1.0) AS average_price FROM orders GROUP BY 1"
    objections = iter([("OTHER", "The query should only filter for revenue."), ("MISSING_DELIVERED_FILTER", "No delivered filter."),
                       ("FANOUT", "Joins order_payments."), ("OTHER", "Wrong price.")])

    def validator(c):
        rule, fb = next(objections)
        return final(json.dumps({"verdict": "reject", "rule": rule, "evidence": "", "feedback": fb}))
    sl.reset({"Router": lambda c: final(json.dumps({"decision": "proceed", "message": "", "standalone_question": "How many items are sold per status and what is the average price?"})),
              "Senior Data Analyst": lambda c: react("run_sql", {"query": sql}) if not c["observations"] else final("ok"),
              "Result Validator": validator, "Presenter": lambda c: final("Here are the statuses. Assumptions: all dates.")})
    r = run_question("How many items are sold per status and what is the average price?")
    assert r.status == "answered", r.answer
    assert r.validator_rejections == 0 and r.failures == 0
    assert any("ignored" in t for t in r.trace)


def test_pipeline_unneeded_filter_is_removed_on_retry():
    def analyst(c):
        sql = Q15_SQL_OK if "FEEDBACK" in c["all_text"] else Q15_SQL_FILTERED
        obs = c["observations"]
        if not obs:
            return react("run_sql", {"query": sql})
        if len(obs) == 1:
            return react("analyze_results", {"operation": "percentile", "column": "average_item_price", "q": 90})
        return final("done")
    sl.reset({"Router": lambda c: final(json.dumps({"decision": "proceed", "message": "", "standalone_question": Q15})),
              "Senior Data Analyst": analyst,
              "Result Validator": lambda c: final(json.dumps({"verdict": "approve", "rule": "", "evidence": "", "feedback": ""})),
              "Presenter": lambda c: final("The 90th percentile is shown. Assumptions: all dates.")})
    r = run_question(Q15)
    assert r.status == "answered" and r.failures == 1 and "order_status" not in r.sql
