import json
import os

import pytest

os.environ["OLIST_LLM_BACKEND"] = "scripted"

from app.db import execute_readonly  # noqa: E402
from app.guardrails import GuardrailViolation, clean_sql, validate_sql  # noqa: E402
from app.pipeline import has_metric, run_question  # noqa: E402
from tests import scripted_llm as sl  # noqa: E402
from tests.scripted_llm import final, react  # noqa: E402
from tests.test_pipeline import validator_ok  # noqa: E402


def proceed(ctx):
    return final(json.dumps({"decision": "proceed", "message": "", "standalone_question": "x"}))


@pytest.mark.parametrize("q", ["How are we doing?", "Compare the two regions.", "Give me the stats.", "Show me the trend.",
                               "Which products are the best?", "Hello"])
def test_vague_first_messages_are_clarified_even_if_router_proceeds(q):
    sl.reset({"Router": proceed})
    r = run_question(q)
    assert r.status == "clarify" and "run_sql" not in r.tools_used and "?" in r.answer


@pytest.mark.parametrize("q", ["Which states buy the most?", "What are the busiest months?", "Orders per city",
                               "Which payment type is popular?"])
def test_short_real_questions_are_not_clarified(q):
    assert has_metric(q)


def test_vague_follow_up_with_history_still_proceeds():
    sl.reset({"Router": proceed,
              "Senior Data Analyst": lambda c: react("run_sql", {"query": "SELECT COUNT(*) AS n FROM orders"}) if not c["observations"] else final("ok"),
              "Result Validator": validator_ok, "Presenter": lambda c: final("600. Assumptions: none.")})
    history = [{"role": "user", "content": "How many orders?"}, {"role": "assistant", "content": "600", "sql": "SELECT 1", "status": "answered"}]
    assert run_question("only the best ones", history=history).status == "answered"


@pytest.mark.parametrize("raw", [
    "SELECT COUNT(*) AS n\\nFROM orders",                         # literal backslash-n from the model
    "```sql\nSELECT COUNT(*) AS n FROM orders\n```",
    "\x1b[4mSELECT\x1b[0m COUNT(*) AS n FROM orders",
    "WITH a AS (\\n SELECT order_id FROM orders\\n) SELECT COUNT(*) AS n FROM a",
])
def test_sql_formatting_slips_are_repaired(raw):
    assert validate_sql(raw).sql
    df, _, _ = execute_readonly(raw)
    assert len(df) == 1


def test_cleaning_never_weakens_the_guardrail():
    for bad in ["DROP TABLE orders", "SELECT 1;\\nDROP TABLE orders", "```sql\nDELETE FROM orders\n```"]:
        with pytest.raises(GuardrailViolation):
            validate_sql(bad)


def test_parse_error_message_has_no_ansi_codes():
    with pytest.raises(GuardrailViolation) as e:
        validate_sql("SELECT FROM WHERE (((")
    assert "\x1b" not in str(e.value) and "[4m" not in str(e.value)
