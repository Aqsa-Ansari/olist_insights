"""Patch 5: schema-aware error hints, validator/analysis wording, agent trace."""
import json
import os

import pytest

os.environ["OLIST_LLM_BACKEND"] = "scripted"

from app import config, memory, tools, state  # noqa: E402
from app.pipeline import run_question  # noqa: E402
from app.sql_hints import error_hint  # noqa: E402
from tests import scripted_llm as sl  # noqa: E402
from tests.scripted_llm import final, react  # noqa: E402
from tests.test_pipeline import validator_ok  # noqa: E402


def test_hint_column_belongs_to_another_table():
    sql = "SELECT t.x, p.product_category_name_english FROM products p GROUP BY 1"
    h = error_hint("no such column: p.product_category_name_english", sql)
    assert "alias 'p' refers to table 'products'" in h
    assert "product_category_name_translation" in h and "ON" in h and "product_category_name" in h


def test_hint_alias_points_at_wrong_table():
    sql = "SELECT oi.seller_id FROM order_reviews oi JOIN orders o ON o.order_id = oi.order_id"
    h = error_hint("no such column: oi.seller_id", sql)
    assert "alias 'oi' refers to table 'order_reviews'" in h and "order_items" in h


def test_hint_typo_suggests_close_match_and_unknown_alias():
    assert "order_status" in error_hint("no such column: order_stat", "SELECT order_stat FROM orders")
    assert "not defined" in error_hint("no such column: zz.price", "SELECT zz.price FROM order_items")
    assert "orders" in error_hint("no such table: ordres", "SELECT 1 FROM ordres")
    assert error_hint("some other error", "SELECT 1") == ""


def test_run_sql_tool_returns_the_hint():
    state.reset("q")
    out = tools.run_sql.run(query="SELECT oi.seller_id FROM order_reviews oi")
    assert "SQL ERROR" in out and "HINT" in out and "order_items" in out


def test_trace_is_recorded_and_logged_and_stored():
    sl.reset({"Router": lambda c: final(json.dumps({"decision": "proceed", "message": "", "standalone_question": "orders by status"})),
              "Senior Data Analyst": lambda c: react("run_sql", {"query": "SELECT order_status, COUNT(*) AS n FROM orders GROUP BY 1"}) if not c["observations"] else final("ok"),
              "Result Validator": validator_ok, "Presenter": lambda c: final("Done. Assumptions: all dates.")})
    r = run_question("How many orders by status?")
    assert any(t.startswith("router: proceed") for t in r.trace)
    assert any(t.startswith("run_sql ok") for t in r.trace) and any(t.startswith("validator: approve") for t in r.trace)
    line = json.loads(config.TRACE_PATH.read_text().splitlines()[-1])
    assert line["status"] == "answered" and line["trace"] == r.trace
    cid = memory.new_chat()
    memory.add_message(cid, "assistant", r.answer, memory.result_to_payload(r))
    assert memory.get_messages(cid)[0]["trace"] == r.trace


def test_validator_is_told_analysis_comes_from_the_tool():
    seen = {}

    def analyst(c):
        obs = c["observations"]
        if not obs:
            return react("run_sql", {"query": "SELECT customer_state AS st, COUNT(*) AS n FROM customers GROUP BY 1"})
        if len(obs) == 1:
            return react("analyze_results", {"operation": "percentile", "column": "n", "q": 90})
        return final("done")

    def validator(c):
        seen["v"] = c["all_text"]
        return final(json.dumps({"verdict": "approve", "feedback": ""}))
    sl.reset({"Router": lambda c: final(json.dumps({"decision": "proceed", "message": "", "standalone_question": "p90"})),
              "Senior Data Analyst": analyst, "Result Validator": validator, "Presenter": lambda c: final("ok. Assumptions: x")})
    r = run_question("What is the 90th percentile of customers per state?")
    assert r.status == "answered"
    assert "computed by the analyze_results tool" in seen["v"] and "NEVER reject because the SQL itself" in seen["v"]
