"""Patch 4: required analysis step, pivot misuse, alias/keyword parse hints."""
import json
import os

import pytest

os.environ["OLIST_LLM_BACKEND"] = "scripted"

from app.guardrails import GuardrailViolation, validate_sql  # noqa: E402
from app.pipeline import required_analysis, run_question  # noqa: E402
from tests import scripted_llm as sl  # noqa: E402
from tests.scripted_llm import final, react  # noqa: E402
from tests.test_pipeline import validator_ok  # noqa: E402


def router(q):
    return lambda c: final(json.dumps({"decision": "proceed", "message": "", "standalone_question": q}))


@pytest.mark.parametrize("q,op", [
    ("Across product categories, what is the 90th percentile of the average item price?", "percentile"),
    ("What is the median order value?", "percentile"),
    ("Is there a correlation between freight and delivery time?", "correlation"),
    ("Show monthly revenue and its month-over-month growth", "growth_rate"),
    ("Give me the 3-month moving average of revenue", "moving_average"),
    ("Pivot revenue by state and year", "pivot"),
    ("What is the total revenue?", ""), ("Rank the months by revenue", ""),
])
def test_required_analysis_detection(q, op):
    assert required_analysis(q) == op


def test_skipping_the_analysis_tool_is_caught_and_retried():
    """The failure seen in manual testing: model ran SQL only, then the validator rejected 3 times."""
    state = {"round": 0}

    def analyst(c):
        obs = c["observations"]
        if not obs:
            state["round"] += 1
            return react("run_sql", {"query": "SELECT customer_state AS st, COUNT(*) AS n FROM customers GROUP BY 1"})
        if len(obs) == 1 and state["round"] >= 2:                 # second round follows the feedback
            assert "analyze_results" in c["all_text"]
            return react("analyze_results", {"operation": "percentile", "column": "n", "q": 90})
        return final("done")

    sl.reset({"Router": router("90th percentile of customers per state"), "Senior Data Analyst": analyst,
              "Result Validator": validator_ok, "Presenter": lambda c: final("The 90th percentile is shown. Assumptions: all dates.")})
    r = run_question("What is the 90th percentile of customers per state?")
    assert r.status == "answered" and "analyze_results" in r.tools_used and r.failures == 1


def test_model_that_never_uses_the_tool_ends_gracefully_without_data():
    sl.reset({"Router": router("90th percentile of customers per state"),
              "Senior Data Analyst": lambda c: react("run_sql", {"query": "SELECT COUNT(*) AS n FROM customers"}) if not c["observations"] else final("done"),
              "Result Validator": validator_ok, "Presenter": lambda c: final("x")})
    r = run_question("What is the 90th percentile of customers per state?")
    assert r.status == "failed" and r.df is None and "analysis step" in r.answer


def test_unrequested_pivot_does_not_replace_the_table():
    def analyst(c):
        obs = c["observations"]
        if not obs:
            return react("run_sql", {"query": "SELECT strftime('%Y-%m', order_purchase_timestamp) AS month, COUNT(*) AS n, RANK() OVER (ORDER BY COUNT(*) DESC) AS rnk FROM orders GROUP BY 1"})
        if len(obs) == 1:
            return react("analyze_results", {"operation": "pivot", "index": "rnk", "columns": "month", "values": "n"})
        return final("done")
    sl.reset({"Router": router("monthly orders and rank"), "Senior Data Analyst": analyst, "Result Validator": validator_ok,
              "Presenter": lambda c: final("Ranked. Assumptions: all dates.")})
    r = run_question("For each month, how many orders and how does each month rank?")
    assert r.status == "answered"
    assert list(r.df.columns) == ["month", "n", "rnk"] and r.df["n"].notna().all()


def test_requested_pivot_is_applied():
    def analyst(c):
        obs = c["observations"]
        if not obs:
            return react("run_sql", {"query": "SELECT customer_state AS st, order_status AS s, COUNT(*) AS n FROM orders o JOIN customers c ON c.customer_id=o.customer_id GROUP BY 1,2"})
        if len(obs) == 1:
            return react("analyze_results", {"operation": "pivot", "index": "st", "columns": "s", "values": "n"})
        return final("done")
    sl.reset({"Router": router("Pivot order counts by state and status"), "Senior Data Analyst": analyst, "Result Validator": validator_ok,
              "Presenter": lambda c: final("Pivoted. Assumptions: all dates.")})
    r = run_question("Pivot order counts by state and status")
    assert r.status == "answered" and "delivered" in list(r.df.columns)


@pytest.mark.parametrize("sql", [
    "SELECT AVG(or.review_score) FROM order_reviews or",
    "SELECT o.order_id FROM orders o JOIN order_items and ON and.order_id = o.order_id",
])
def test_keyword_alias_errors_explain_the_cause(sql):
    with pytest.raises(GuardrailViolation) as e:
        validate_sql(sql)
    assert "keyword used as an alias" in str(e.value)
