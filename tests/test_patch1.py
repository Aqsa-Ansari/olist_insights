"""Regression tests for the bugs found in manual testing (Router over-asking, side questions, charts)."""
import json
import os

import pandas as pd
import pytest

os.environ["OLIST_LLM_BACKEND"] = "scripted"

from app.charts import auto_chart, build_figure, chartable  # noqa: E402
from app.pipeline import chart_preference, has_metric, run_question  # noqa: E402
from tests import scripted_llm as sl  # noqa: E402
from tests.scripted_llm import final, react  # noqa: E402
from tests.test_pipeline import validator_ok  # noqa: E402

# the questions that really failed in manual testing, plus the benchmark's truly ambiguous ones
REPORTED = [
    "For each month of 2017, what was the revenue, and how does each month rank by revenue (1 = highest)?",
    "Across product categories, what is the 90th percentile of the average item price?",
    "What about customers instead of sellers?",
    "How many customers are there in each state?",
    "What is the total revenue?",
    "Which payment type is the most popular?",
    "What is the average review score for each product category in English?",
    "How many orders were delivered late, by state?",
    "Show the monthly revenue for 2017 together with its month-over-month growth rate.",
]
TRULY_AMBIGUOUS = ["Which products are the best?", "How are we doing?", "Compare the two regions.", "Show me the trend.",
                   "What's the best?", "Give me the stats."]


@pytest.mark.parametrize("q", REPORTED)
def test_reported_questions_have_a_metric(q):
    assert has_metric(q)


@pytest.mark.parametrize("q", TRULY_AMBIGUOUS)
def test_truly_ambiguous_still_ask(q):
    assert not has_metric(q)


def always_clarify(ctx):
    if not ctx["observations"]:
        return react("ask_user", {"question": "Which specific metric do you mean?"})
    return final(json.dumps({"decision": "clarify", "message": "", "standalone_question": ""}))


def analyst_count(ctx):
    obs = ctx["observations"]
    if not obs:
        return react("run_sql", {"query": "SELECT COUNT(*) AS n FROM orders"})
    if len(obs) == 1:                       # questions that need an analysis step (percentile / growth) get one
        text = ctx["all_text"].split("QUESTION:")[1].split("\n")[0].lower()
        if "percentile" in text:
            return react("analyze_results", {"operation": "percentile", "column": "n", "q": 90})
        if "growth" in text:
            return react("analyze_results", {"operation": "growth_rate", "column": "n"})
    return final("ok")


def presenter(text="There are 600 orders. Assumptions: all dates in the data."):
    return lambda c: final(text)


@pytest.mark.parametrize("q", REPORTED)
def test_router_over_asking_is_overridden_in_code(q):
    sl.reset({"Router": always_clarify, "Senior Data Analyst": analyst_count,
              "Result Validator": validator_ok, "Presenter": presenter()})
    r = run_question(q)
    assert r.status == "answered", (q, r.status, r.answer)
    assert r.decision == "proceed"


def test_ambiguous_question_still_gets_clarification():
    sl.reset({"Router": always_clarify})
    r = run_question("Which products are the best?")
    assert r.status == "clarify" and "metric" in r.answer


def test_only_one_clarification_in_a_row():
    sl.reset({"Router": always_clarify, "Senior Data Analyst": analyst_count,
              "Result Validator": validator_ok, "Presenter": presenter()})
    history = [{"role": "user", "content": "Which products are the best?"},
               {"role": "assistant", "content": "By revenue or reviews?", "status": "clarify"}]
    r = run_question("whatever you think", history=history)
    assert r.status == "answered" and "Which products are the best?" in r.standalone_question


def test_follow_up_gets_context_when_router_over_asks():
    seen = {}

    def analyst(ctx):
        seen["text"] = ctx["all_text"]
        return analyst_count(ctx)
    sl.reset({"Router": always_clarify, "Senior Data Analyst": analyst, "Result Validator": validator_ok, "Presenter": presenter()})
    history = [{"role": "user", "content": "What are the top 5 states by number of sellers?"},
               {"role": "assistant", "content": "SP is highest.", "sql": "SELECT seller_state FROM sellers GROUP BY 1", "status": "answered"}]
    r = run_question("What about customers instead of sellers?", history=history)
    assert r.status == "answered"
    assert "top 5 states by number of sellers" in seen["text"]


def test_side_question_gets_direct_reply_no_sql_no_chart():
    sl.reset({"Router": lambda c: final(json.dumps({"decision": "answer", "message": "SP is the state of Sao Paulo.", "standalone_question": ""}))})
    r = run_question("What does SP stand for?")
    assert r.status == "direct" and "Sao Paulo" in r.answer
    assert r.df is None and r.figure is None and r.sql == "" and "run_sql" not in r.tools_used


def test_empty_result_is_answered_not_refused_and_has_no_chart():
    sl.reset({"Router": lambda c: final(json.dumps({"decision": "proceed", "message": "", "standalone_question": "orders in 2030"})),
              "Senior Data Analyst": lambda c: react("run_sql", {"query": "SELECT order_id FROM orders WHERE strftime('%Y', order_purchase_timestamp) = '2030'"}) if not c["observations"] else final("none"),
              "Result Validator": validator_ok,
              "Presenter": lambda c: react("create_chart", {"chart_type": "bar", "x": "order_id", "y": "order_id", "title": "x"}) if c["calls"] == 1 else final("No orders matched. The data covers 2016-09 to 2018-10.")})
    r = run_question("How many orders were placed in 2030?")
    assert r.status == "answered" and len(r.df) == 0 and r.figure is None


# ----------------------------------------------------------------- chart rules
def test_chartable_rules():
    assert not chartable(pd.DataFrame({"n": [5]}))
    assert not chartable(pd.DataFrame({"a": ["x"], "n": [1]}))
    assert not chartable(pd.DataFrame({"a": ["x", "y"], "b": ["p", "q"]}))
    assert not chartable(pd.DataFrame())
    assert chartable(pd.DataFrame({"a": ["x", "y"], "n": [1, 2]}))
    assert chartable(pd.DataFrame({"x": [1.0, 2.0], "y": [3.0, 4.0]}))


def test_many_bars_limited_and_pie_converted():
    df = pd.DataFrame({"c": [f"c{i}" for i in range(40)], "n": range(40)})
    fig = build_figure(df, "bar", "c", "n", "t")
    assert len(fig.data[0].x) == 15 and "top 15 of 40" in fig.layout.meta["note"]
    fig = build_figure(df.head(10), "pie", "c", "n", "t")
    assert fig.data[0].type == "bar" and "pie chart" in fig.layout.meta["note"]
    fig = build_figure(df.head(5), "pie", "c", "n", "t")
    assert fig.data[0].type == "pie"


@pytest.mark.parametrize("text,expected", [
    ("show it as a pie chart", "pie"), ("make a bar chart of revenue", "bar"), ("plot this as a line graph", "line"),
    ("revenue by state, no chart please", "none"), ("without a chart", "none"), ("What is the total revenue?", ""),
    ("chart the revenue as a bar", "bar")])
def test_chart_preference(text, expected):
    assert chart_preference(text) == expected


def _chart_flow(question, create=None, rows_sql="SELECT order_status, COUNT(*) AS n FROM orders GROUP BY 1 ORDER BY 1"):
    def presenter_h(c):
        if create and c["calls"] == 1:
            return react("create_chart", create)
        return final("Here you go. Assumptions: all dates.")
    sl.reset({"Router": lambda c: final(json.dumps({"decision": "proceed", "message": "", "standalone_question": question})),
              "Senior Data Analyst": lambda c: react("run_sql", {"query": rows_sql}) if not c["observations"] else final("ok"),
              "Result Validator": validator_ok, "Presenter": presenter_h})
    return run_question(question)


def test_explicit_no_chart_wins():
    r = _chart_flow("orders by status, no chart", create={"chart_type": "bar", "x": "order_status", "y": "n", "title": "t"})
    assert r.status == "answered" and r.figure is None


def test_explicit_chart_type_is_enforced_even_if_model_forgets():
    r = _chart_flow("show orders by status as a pie chart")
    assert r.figure is not None and r.figure.data[0].type in ("pie", "bar")


def test_model_chart_kept_when_useful_and_dropped_for_single_row():
    r = _chart_flow("orders by status", create={"chart_type": "bar", "x": "order_status", "y": "n", "title": "t"})
    assert r.figure is not None
    r = _chart_flow("how many orders", create={"chart_type": "bar", "x": "n", "y": "n", "title": "t"},
                    rows_sql="SELECT COUNT(*) AS n FROM orders")
    assert r.figure is None
