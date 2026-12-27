"""Production path: CrewAI's real OpenAI client with native function calling, against a local fake server."""
import json

from app import llm
from app.pipeline import run_question
from tests.helpers.fake_openai import FakeOpenAI


def handler(role, messages, tools):
    done = any(m["role"] == "tool" for m in messages)
    retried = "required analysis step" in str(messages)
    if role == "Router":
        return json.dumps({"decision": "proceed", "standalone_question": "p90 of orders per status",
                           "analysis": "percentile"})
    if role == "Senior Data Analyst":
        if done:
            return "computed"
        if retried:
            return ("analyze_results", {"operation": "percentile", "column": "n", "q": 90})
        return ("run_sql", {"query": "SELECT order_status, COUNT(*) AS n FROM orders GROUP BY 1"})
    if role == "Result Validator":
        return json.dumps({"verdict": "approve"})
    return "Done. Assumptions: all dates." if done else ("create_chart", {"chart_type": "bar", "x": "order_status", "y": "n"})


def test_full_run_with_native_tool_calls_and_a_guardrail_retry(monkeypatch):
    llm.set_llm_factory(None)
    with FakeOpenAI(handler) as server:
        monkeypatch.setenv("OPENAI_BASE_URL", server.url)
        monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
        r = run_question("What is the 90th percentile of orders per status?")
        calls = len(server.requests)
    assert r.status == "answered", r.answer
    assert r.tools_used == ["run_sql", "analyze_results", "create_chart"] and r.figure is not None
    assert r.llm_calls == calls and r.total_tokens == 110 * calls          # usage is not double counted
