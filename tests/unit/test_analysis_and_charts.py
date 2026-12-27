import numpy as np
import pandas as pd
import pytest

from app.analysis import run_analysis
from app.charts import build_figure, chartable


def test_growth_from_zero_is_undefined_not_infinite():
    res = run_analysis(pd.DataFrame({"v": [0, 10, 5]}), "growth_rate", "v")
    assert not np.isinf(res.table["v_growth_pct"].dropna()).any() and res.table["v_growth_pct"].iloc[2] == -50


def test_percentile_and_correlation_return_the_number():
    df = pd.DataFrame({"x": [1, 2, 3, 4], "y": [2, 4, 6, 8]})
    assert run_analysis(df, "percentile", "y", q=50).scalar == 5
    assert run_analysis(df, "correlation", "x", "y").scalar == pytest.approx(1)
    with pytest.raises(ValueError):
        run_analysis(df, "exec", "x")


def test_chartable_rules():
    assert not chartable(pd.DataFrame({"n": [5]}))
    assert not chartable(pd.DataFrame({"a": ["x", "y"], "b": ["p", "q"]}))
    assert chartable(pd.DataFrame({"a": ["x", "y"], "n": [1, 2]}))


def test_long_bar_charts_keep_the_query_order():
    df = pd.DataFrame({"c": [f"c{i}" for i in range(40)], "n": range(40)})
    ascending = build_figure(df, "bar", "c", "n")
    assert list(ascending.data[0].y)[:3] == [0, 1, 2]            # a "lowest first" question stays lowest first
    shuffled = build_figure(df.sample(frac=1, random_state=1), "bar", "c", "n")
    assert max(shuffled.data[0].y) == 39 and len(shuffled.data[0].y) == 15


def test_time_series_are_never_cut_to_the_largest():
    df = pd.DataFrame({"month": [f"20{17 + i // 12}-{i % 12 + 1:02d}" for i in range(30)], "n": range(30)})
    assert len(build_figure(df, "bar", "month", "n").data[0].x) == 30


def test_pie_with_many_slices_becomes_a_bar():
    df = pd.DataFrame({"c": list("abcdefgh"), "n": range(8)})
    fig = build_figure(df, "pie", "c", "n")
    assert fig.data[0].type == "bar" and "pie chart" in fig.layout.meta["note"]
