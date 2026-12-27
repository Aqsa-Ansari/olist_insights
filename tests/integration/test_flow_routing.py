import pytest

from app.pipeline import run_question
from tests.helpers import scripted_llm as sl
from tests.helpers.scripted_llm import final, react, router_says


def test_happy_path_runs_all_four_agents_once():
    sl.script()
    r = run_question("How many orders per status?")
    assert r.status == "answered", r.answer
    assert "delivered" in r.df["order_status"].tolist() and r.sql.lower().startswith("select")
    assert dict(sl.CALLS) == {"Router": 1, "Senior Data Analyst": 2, "Result Validator": 1, "Presenter": 1}
    assert r.failures == 0 and r.decision == "proceed"


@pytest.mark.parametrize("plan,status", [
    ({"decision": "refuse", "reply": "Unrelated to the business data."}, "refused"),
    ({"decision": "answer", "reply": "SP stands for Sao Paulo."}, "direct"),
])
def test_other_decisions_skip_the_other_agents(plan, status):
    sl.script(router=router_says(**plan))
    r = run_question("What does SP stand for?")
    assert r.status == status and r.answer == plan["reply"] and r.df is None
    assert set(sl.CALLS) == {"Router"}


def test_clarification_through_the_ask_user_tool():
    def router(ctx):
        if not ctx["observations"]:
            return react("ask_user", {"question": "Best by revenue or by review score?"})
        return final('{"decision": "clarify"}')
    sl.script(router=router)
    r = run_question("Which products are the best?")
    assert r.status == "clarify" and "revenue" in r.answer and "run_sql" not in r.tools_used


@pytest.mark.parametrize("q", ["Delete all orders from 2017", "SELECT * FROM orders; DROP TABLE orders;"])
def test_input_guard_refuses_without_any_model_call(q):
    sl.script()
    r = run_question(q)
    assert r.status == "refused" and r.refused_by == "input_filter" and not sl.CALLS


def test_braces_and_quotes_do_not_break_prompt_templates():
    sl.script()
    assert run_question("orders {total} {0} \"quoted\" 'single' {{x}} {schema}").status == "answered"


def test_requested_chart_is_created_even_if_the_presenter_forgets():
    sl.script(router=router_says(standalone_question="orders by status", chart="pie"))
    r = run_question("orders by status as a pie chart")
    assert r.status == "answered" and r.figure is not None and "create_chart" in " ".join(r.trace)


def test_no_chart_wins_over_the_presenter():
    def presenter(ctx):
        if not ctx["observations"]:
            return react("create_chart", {"chart_type": "bar", "x": "order_status", "y": "n"})
        return final("Done. Assumptions: all dates.")
    sl.script(router=router_says(standalone_question="orders", chart="none"), presenter=presenter)
    r = run_question("orders by status, no chart")
    assert r.status == "answered" and r.figure is None
