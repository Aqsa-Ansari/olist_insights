from app import config
from app.state import AnalyticsState, RunContext
from app.tools import build_tools


def make(**state):
    S = AnalyticsState(**state)
    return build_tools(RunContext(lambda: S)), S


def test_runs_are_isolated_from_each_other():
    a, sa = make()
    b, sb = make()
    a["run_sql"].run(query="SELECT COUNT(*) AS n FROM orders")
    assert sa.result.rows == [[600]] and sb.result is None and sb.sql_calls == 0


def test_sql_errors_carry_a_schema_hint_and_use_the_retry_budget():
    t, S = make()
    out = t["run_sql"].run(query="SELECT oi.seller_id FROM order_reviews oi")
    assert "SQL ERROR" in out and "HINT" in out and "order_items" in out and S.failures == 1


def test_call_limit():
    t, S = make(sql_calls=config.MAX_SQL_CALLS)
    assert "RETRY LIMIT REACHED" in t["run_sql"].run(query="SELECT 1 FROM orders")


def test_dictionary_and_describe():
    t, S = make()
    assert "Revenue" in t["lookup_data_dictionary"].run(term="revenue")
    assert "masked" in t["describe_table"].run(table_name="customers")
    assert "does not exist" in t["describe_table"].run(table_name="nope")
    assert "No glossary entry" in t["lookup_data_dictionary"].run(term="a")


def test_pivot_replaces_the_table_only_when_planned():
    query = "SELECT order_status AS s, customer_state AS st, COUNT(*) AS n FROM orders o JOIN customers c ON c.customer_id = o.customer_id GROUP BY 1, 2"
    for planned, expected in (("none", False), ("pivot", True)):
        t, S = make()
        S.plan.analysis = planned
        t["run_sql"].run(query=query)
        t["analyze_results"].run(operation="pivot", index="st", columns="s", values="n")
        assert (S.analysis_table is not None) is expected
