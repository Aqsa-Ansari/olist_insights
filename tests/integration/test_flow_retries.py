"""Self-correction, the Validator loop and graceful failures."""
import json

from app import config
from app.pipeline import run_question
from tests.helpers import scripted_llm as sl
from tests.helpers.scripted_llm import final, react, router_says


def fix_after_error(ctx):
    obs = ctx["observations"]
    if not obs:
        return react("run_sql", {"query": "SELECT order_state, COUNT(*) AS n FROM orders GROUP BY 1"})
    if "SQL ERROR" in obs[-1] or "TIMEOUT" in obs[-1]:
        return react("run_sql", {"query": "SELECT order_status, COUNT(*) AS n FROM orders GROUP BY 1"})
    return final("Fixed.")


def rejects(times):
    n = {"i": 0}

    def h(ctx):
        n["i"] += 1
        if n["i"] <= times:
            return final(json.dumps({"verdict": "reject", "evidence": "FROM orders", "feedback": "add the filter"}))
        return final(json.dumps({"verdict": "approve"}))
    return h


def test_sql_error_is_corrected_inside_the_task():
    sl.script(analyst=fix_after_error)
    r = run_question("orders by status")
    assert r.status == "answered" and r.failures == 1 and [q["ok"] for q in r.queries] == [False, True]


def test_one_rejection_gives_one_revision():
    sl.script(validator=rejects(1))
    r = run_question("orders by status")
    assert r.status == "answered" and r.validator_rejections == 1
    assert sl.CALLS["Router"] == 1 and sl.CALLS["Result Validator"] == 2 and "Revising" in r.steps


def test_permanent_rejection_stops_at_the_cap_and_shows_no_data():
    sl.script(validator=rejects(99))
    r = run_question("orders by status")
    assert r.status == "failed" and r.df is None and "not showing a result" in r.answer
    assert r.validator_rejections == config.MAX_RETRIES + 1 and sl.CALLS["Presenter"] == 0


def test_a_failed_revision_never_revives_the_rejected_result():
    def analyst(ctx):
        sql = "SELECT nope FROM orders" if "reviewer rejected" in ctx["all_text"] else \
              "SELECT order_status, COUNT(*) AS n FROM orders GROUP BY 1"
        if not ctx["observations"]:
            return react("run_sql", {"query": sql})
        return final("done")
    sl.script(analyst=analyst, validator=rejects(1))
    r = run_question("orders by status")
    assert r.status == "failed" and r.df is None and sl.CALLS["Presenter"] == 0


def test_bad_sql_forever_is_bounded():
    n = {"i": 0}

    def analyst(ctx):
        if ctx["observations"] and "RETRY LIMIT" in ctx["observations"][-1]:
            return final("I could not do it.")
        n["i"] += 1
        return react("run_sql", {"query": f"SELECT bad_col{n['i']} FROM orders"})
    sl.script(analyst=analyst)
    r = run_question("orders with an impossible attribute")
    assert r.status == "failed" and r.df is None and len(r.queries) <= config.MAX_SQL_CALLS
    assert sl.CALLS["Result Validator"] == 0


def test_missing_planned_analysis_is_sent_back_to_the_analyst():
    def analyst(ctx):
        retry = "required analysis step" in ctx["all_text"]
        if not retry:
            if not ctx["observations"]:
                return react("run_sql", {"query": "SELECT customer_state AS st, COUNT(*) AS n FROM customers GROUP BY 1"})
            return final("done")
        if not ctx["observations"]:
            return react("analyze_results", {"operation": "percentile", "column": "n", "q": 90})
        return final("done")
    sl.script(router=router_says(standalone_question="p90 of customers per state", analysis="percentile"), analyst=analyst)
    r = run_question("90th percentile of customers per state")
    assert r.status == "answered" and r.analysis_value is not None and r.failures == 1


def test_injected_faults_are_recovered():
    for mode in ("bad_column", "timeout"):
        sl.script(analyst=fix_after_error)
        r = run_question("orders by status", inject=mode)
        assert r.status == "answered" and r.failures >= 1, (mode, r.answer)


def test_database_outage(monkeypatch, tmp_path):
    for setup in ("inject", "missing"):
        sl.script(analyst=fix_after_error)
        if setup == "missing":
            monkeypatch.setattr(config, "DB_PATH", tmp_path / "missing.db")
        r = run_question("orders by status", inject="db_down" if setup == "inject" else "")
        assert r.status == "error" and "database" in r.answer.lower() and r.df is None


def test_model_outage_hides_the_api_key():
    def boom(ctx):
        raise RuntimeError("401 Incorrect API key provided: sk-abc123SECRET")
    sl.script(router=boom)
    r = run_question("How many orders are there?")
    assert r.status == "error" and "SECRET" not in r.answer and "sk-***" in r.answer


def test_presenter_outage_still_shows_the_verified_table():
    def boom(ctx):
        raise RuntimeError("rate limit")
    sl.script(presenter=boom)
    r = run_question("orders by status")
    assert r.status == "answered" and r.df is not None and "presenter unavailable" in r.grounding_warnings[0]
