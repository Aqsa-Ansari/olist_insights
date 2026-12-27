"""The Flow state: structured, persisted per conversation, and clean at the start of each turn."""
from crewai.flow.persistence import SQLiteFlowPersistence

from app import config
from app.pipeline import run_question
from tests.helpers import scripted_llm as sl
from tests.helpers.scripted_llm import final, router_says


def stored(chat_id):
    return SQLiteFlowPersistence(str(config.FLOW_STATE_PATH)).load_state(chat_id)


def test_history_is_restored_from_the_flow_state():
    seen = []

    def router(ctx):
        seen.append(ctx["all_text"])
        return router_says(standalone_question="orders by status")(ctx)
    sl.script(router=router)
    run_question("How many orders per status?", chat_id="chat-1")
    run_question("and as a table?", chat_id="chat-1")
    assert "How many orders per status?" in seen[-1] and "SQL: SELECT order_status" in seen[-1]
    state = stored("chat-1")
    assert [t["role"] for t in state["history"]] == ["user", "assistant", "user", "assistant"]
    assert state["result"] is None and state["figure_json"] == ""          # no data rows are persisted


def test_per_turn_fields_do_not_leak_into_the_next_turn():
    sl.script()
    first = run_question("orders by status", chat_id="chat-2")
    sl.script(router=router_says(decision="refuse", reply="No."))
    second = run_question("tell me a joke", chat_id="chat-2")
    assert first.sql and not second.sql and not second.tools_used and second.failures == 0


def test_conversations_are_separate_and_isolated_runs_store_nothing():
    sl.script()
    run_question("orders by status", chat_id="a")
    run_question("orders by status")
    assert stored("b") is None and len(stored("a")["history"]) == 2
