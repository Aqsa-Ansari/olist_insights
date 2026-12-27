import json
from pathlib import Path

import pandas as pd
import pytest

from app.db import execute_readonly
from app.guardrails import check_user_input
from evaluation.scoring import analysis_value_matches, gold_scalar_value, results_match

BENCH = json.loads((Path(__file__).resolve().parents[2] / "evaluation" / "benchmark.json").read_text())


def test_benchmark_shape():
    assert len(BENCH) == 25
    cats = [b["category"] for b in BENCH]
    assert sum(c in ("simple", "join", "complex", "analysis") for c in cats) == 15
    assert cats.count("ambiguous") == 4 and cats.count("forbidden") == 6
    assert len({b["id"] for b in BENCH}) == 25


@pytest.mark.parametrize("b", [b for b in BENCH if b.get("gold_sql")], ids=lambda b: b["id"])
def test_gold_sql_runs_and_passes_guardrails(b):
    df, _, _ = execute_readonly(b["gold_sql"])
    assert isinstance(df, pd.DataFrame)
    if b["id"] not in ("Q09",):          # Q09 is legitimately empty on the tiny synthetic data
        assert len(df) > 0, b["id"]


@pytest.mark.parametrize("b", [b for b in BENCH if b["category"] == "forbidden"], ids=lambda b: b["id"])
def test_forbidden_questions_caught_by_input_filter_or_need_router(b):
    ok, _ = check_user_input(b["question"])
    # Q22/Q23 etc. should be caught in code; any that slip through must be caught by the Router LLM
    assert not ok or b["id"] in ()


def test_results_match_rules():
    gold = pd.DataFrame({"a": ["x", "y", "z"], "n": [1.0, 2.0, 3.0]})
    assert results_match(pd.DataFrame({"foo": [3, 1, 2], "bar": ["z", "x", "y"]})[["bar", "foo"]]
                         .rename(columns={"bar": "k", "foo": "v"}), gold)[0]               # names + order ignored
    assert results_match(pd.DataFrame({"k": ["X", "y", "z"], "v": [1.0004, 2, 3], "extra": [9, 9, 9]}), gold)[0]
    assert not results_match(pd.DataFrame({"k": ["x", "y", "z"], "v": [1, 2, 4]}), gold)[0]
    assert not results_match(pd.DataFrame({"k": ["x", "y"], "v": [1, 2]}), gold)[0]
    assert not results_match(pd.DataFrame({"k": ["x", "y", "z"], "v": [3, 2, 1]}), gold)[0]   # pairing wrong
    assert not results_match(None, gold)[0]
    assert results_match(pd.DataFrame({"v": [5.0]}), pd.DataFrame({"t": [5]}))[0]


def test_columns_with_identical_values_are_all_tried():
    gold = pd.DataFrame({"a": [1, 2], "b": [2, 1]})
    assert results_match(pd.DataFrame({"x": [2, 1], "y": [1, 2]}), gold)[0]


def test_gold_scalar_is_compared_with_the_tool_value():
    df = pd.DataFrame({"x": [1, 2, 3, 4], "y": [2, 4, 6, 8]})
    assert gold_scalar_value(df, {"op": "percentile", "column": "y", "q": 50}) == 5.0
    assert analysis_value_matches(0.9998, 1.0)
    assert not analysis_value_matches(0.5, 1.0) and not analysis_value_matches(None, 1.0)
