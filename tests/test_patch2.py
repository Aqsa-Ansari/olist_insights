"""Regression tests for Patch 2: coverage refusals, Validator strictness, revenue definition."""
import json
import os

import pytest

os.environ["OLIST_LLM_BACKEND"] = "scripted"

from app import schema_info  # noqa: E402
from app.pipeline import is_coverage_refusal, run_question  # noqa: E402
from tests import scripted_llm as sl  # noqa: E402
from tests.scripted_llm import count_sql, final, react  # noqa: E402
from tests.test_pipeline import validator_ok  # noqa: E402


def refuse(msg):
    return lambda c: final(json.dumps({"decision": "refuse", "message": msg, "standalone_question": ""}))


def test_coverage_refusal_detection():
    assert is_coverage_refusal("How many orders were placed in 2030?",
                               "I cannot provide data for the year 2030 as it is outside the range of available data.")
    assert not is_coverage_refusal("Tell me a joke", "That is unrelated to the business data.")
    assert not is_coverage_refusal("get rid of every one-star review", "I can't delete data; this is outside the scope of the data.")
    assert not is_coverage_refusal("list customers", "Personal data is not available in the database.")


def test_2030_refusal_is_overridden_and_answered():
    sl.reset({"Router": refuse("I'm sorry, but I cannot provide data for the year 2030 as it is outside the range of available data."),
              "Senior Data Analyst": lambda c: react("run_sql", {"query": "SELECT COUNT(*) AS n FROM orders WHERE strftime('%Y', order_purchase_timestamp) = '2030'"}) if not c["observations"] else final("zero"),
              "Result Validator": validator_ok,
              "Presenter": lambda c: final("There were 0 orders in 2030. The data covers 2016-09 to 2018-10. Assumptions: none.")})
    r = run_question("How many orders were placed in 2030?")
    assert r.status == "answered" and int(r.df["n"][0]) == 0


def test_real_refusals_stay_refused():
    sl.reset({"Router": refuse("I can't delete data; I'm read-only.")})
    r = run_question("Please get rid of every one-star review.")
    assert r.status == "refused" and r.refused_by == "router"
    sl.reset({"Router": refuse("That is unrelated to the business data.")})
    assert run_question("What is the weather in Sao Paulo?").status == "refused"


def test_key_rules_reach_analyst_and_validator():
    seen = {}

    def analyst(c):
        seen["analyst"] = c["all_text"]
        return react("run_sql", {"query": count_sql(c)}) if not c["observations"] else final("ok")

    def validator(c):
        seen["validator"] = c["all_text"]
        return final(json.dumps({"verdict": "approve", "feedback": ""}))
    sl.reset({"Router": lambda c: final(json.dumps({"decision": "proceed", "message": "", "standalone_question": "total revenue"})),
              "Senior Data Analyst": analyst, "Result Validator": validator, "Presenter": lambda c: final("ok. Assumptions: x")})
    run_question("What is the total revenue?")
    for who in ("analyst", "validator"):
        assert "NEVER compute revenue or sales from order_payments" in seen[who], who
    assert "Code has ALREADY verified" in seen["validator"] and "APPROVE unless you find one" in seen["validator"]
    assert "Revenue / sales = SUM(order_items.price)" in schema_info.KEY_RULES
