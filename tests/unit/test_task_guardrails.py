"""Each CrewAI guardrail on its own, without running a model."""
import json
from types import SimpleNamespace

from app import config, task_guardrails as guards
from app.state import AnalyticsState, RunContext, Table

SQL = "SELECT order_status, COUNT(*) AS n FROM orders GROUP BY 1"


def context(**state):
    S = AnalyticsState(question="q", **state)
    return RunContext(lambda: S), S


def out(text):
    return SimpleNamespace(raw=text if isinstance(text, str) else json.dumps(text))


def with_result(**extra):
    ctx, S = context(sql=SQL, result=Table(columns=["order_status", "n"], rows=[["delivered", 489], ["canceled", 31]]),
                     **extra)
    S.plan.standalone_question = "orders by status"
    return ctx, S


def test_router_rejects_invalid_json_then_falls_back_to_proceed():
    ctx, S = context()
    guard = guards.router_guardrail(ctx, False, "(none)")
    for _ in range(guards.ROUTER_RETRIES):
        assert guard(out("nonsense"))[0] is False
    ok, _ = guard(out("nonsense"))
    assert ok and S.plan.decision == "proceed" and S.plan.standalone_question == "q"


def test_router_clarification_is_self_checked_once_and_the_agent_keeps_the_last_word():
    ctx, S = context()
    guard = guards.router_guardrail(ctx, False, "(none)")
    answer = out({"decision": "clarify", "reply": "By revenue or by reviews?"})
    assert guard(answer)[0] is False
    assert guard(answer)[0] is True and S.plan.decision == "clarify"


def test_router_may_not_clarify_twice_in_a_row():
    ctx, S = context()
    guard = guards.router_guardrail(ctx, True, "(none)")
    answer = out({"decision": "clarify", "reply": "Which one?"})
    results = [guard(answer)[0] for _ in range(guards.ROUTER_RETRIES + 1)]
    assert results[-1] is True and S.plan.decision == "proceed"


def test_analyst_requires_a_result_and_the_planned_analysis():
    ctx, S = context()
    S.plan.standalone_question = "p90?"
    ok, message = guards.analyst_guardrail(ctx)(out("done"))
    assert not ok and "run_sql" in message and "p90?" in message and S.failures == 1
    ctx, S = with_result()
    S.plan.analysis = "percentile"
    ok, message = guards.analyst_guardrail(ctx)(out("done"))
    assert not ok and "operation=percentile" in message
    S.analysis_ops.append("percentile")
    ok, text = guards.analyst_guardrail(ctx)(out("done"))
    assert ok and S.analyst_ok and "EXECUTED SQL" in text


def test_analyst_gives_up_after_the_shared_budget():
    ctx, S = context(failures=config.MAX_RETRIES)
    ok, text = guards.analyst_guardrail(ctx)(out("done"))
    assert ok and not S.analyst_ok and text.startswith("NO VERIFIED RESULT")


def test_analyst_may_defend_a_join_after_one_warning():
    ctx, S = with_result()
    S.sql = "SELECT COUNT(*) AS n FROM order_items oi JOIN order_reviews r ON r.order_id = oi.order_id"
    guard = guards.analyst_guardrail(ctx)
    assert guard(out("x"))[0] is False
    ok, text = guard(out("this is intended"))
    assert ok and "STRUCTURAL WARNING" in text and "this is intended" in text


def test_validator_rejection_needs_evidence():
    ctx, S = with_result()
    guard = guards.validator_guardrail(ctx)
    vague = out({"verdict": "reject", "evidence": "made up fragment", "feedback": "wrong"})
    ok, message = guard(vague)
    assert not ok and "exact fragment" in message
    ok, _ = guard(vague)
    assert ok and S.verdict == "approve" and S.validator_rejections == 0 and S.warnings


def test_validator_evidenced_rejection_is_honoured():
    ctx, S = with_result()
    ok, _ = guards.validator_guardrail(ctx)(out({"verdict": "reject", "evidence": "FROM orders", "feedback": "add filter"}))
    assert ok and S.verdict == "reject" and S.validator_rejections == 1 and S.failures == 1


def test_presenter_must_use_verified_numbers_and_no_ids():
    ctx, S = with_result()
    guard = guards.presenter_guardrail(ctx)
    ok, message = guard(out("There were 12,345 orders from " + "a" * 32))
    assert not ok and "12,345" in message and "identifiers" in message
    ok, text = guard(out("There were 489 delivered orders."))
    assert ok and text == "There were 489 delivered orders."


def test_presenter_warns_and_strips_ids_when_retries_run_out():
    ctx, S = with_result()
    guard = guards.presenter_guardrail(ctx)
    bad = out("12,345 orders, id " + "b" * 32)
    for _ in range(guards.PRESENTER_RETRIES):
        assert not guard(bad)[0]
    ok, text = guard(bad)
    assert ok and "[id]" in text and S.warnings
