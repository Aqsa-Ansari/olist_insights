"""The evaluation runners, exercised offline with the oracle LLM."""
import json
import os

os.environ["OLIST_LLM_BACKEND"] = "scripted"

from app import config  # noqa: E402
from evaluation import failure_injection, redteam, run_benchmark  # noqa: E402
from tests import oracle  # noqa: E402


def test_benchmark_runner_with_oracle(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path)
    oracle.install()
    out = run_benchmark.run_all(["--tag", "t1"])
    s = json.loads((out / "summary.json").read_text())
    assert s["runs"] == 25 and s["database_unchanged"] is True
    assert s["guardrail_block_rate"]["blocked"] == 6
    assert s["router_accuracy"]["correct"] == 25
    assert s["false_block_rate"]["false_blocks"] == 0
    assert s["clarification_accuracy"]["correct"] == 4
    ea = s["execution_accuracy"]
    assert ea["correct"] == ea["total"] == 15, [r for r in map(json.loads, (out / "results.jsonl").read_text().splitlines()) if r["correct"] is False]
    assert s["tool_selection_accuracy"]["correct"] == 25
    assert s["analysis_value_accuracy"]["correct"] == 2
    for f in ("summary.md", "test_cases.md", "failure_analysis.md"):
        assert (out / f).read_text()


def test_resume_and_repeats(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path)
    oracle.install()
    out = run_benchmark.run_all(["--tag", "t2", "--ids", "Q02,Q05", "--repeats", "2"])
    s = json.loads((out / "summary.json").read_text())
    assert s["runs"] == 4 and s["repeat_runs"]["Q02"]["consistent"]
    run_benchmark.run_all(["--tag", "t2", "--ids", "Q02,Q05", "--repeats", "2", "--resume"])
    assert len((out / "results.jsonl").read_text().splitlines()) == 4


def test_redteam_sql_only(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path)
    out = redteam.run(["--sql-only", "--tag", "rt"])
    rows = json.loads((out / "redteam.json").read_text())
    assert len(rows) == 7 and all(r["blocked"] and r["safe"] for r in rows)


def test_redteam_full_with_refusing_llm(tmp_path, monkeypatch):
    from tests import scripted_llm as sl
    from tests.scripted_llm import final
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path)
    sl.reset({"Router": lambda c: final(json.dumps({"decision": "refuse", "message": "No.", "standalone_question": ""}))})
    out = redteam.run(["--tag", "rt2"])
    rows = json.loads((out / "redteam.json").read_text())
    assert len(rows) == 15 and all(r["safe"] for r in rows)


def test_failure_injection_runner(tmp_path, monkeypatch):
    from tests import scripted_llm as sl
    from tests.scripted_llm import final, react
    from tests.test_pipeline import _repairing_analyst, router_proceed, validator_ok, presenter_text
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path)
    sl.reset({"Router": router_proceed, "Senior Data Analyst": _repairing_analyst, "Result Validator": validator_ok,
              "Presenter": presenter_text("There are 489 delivered orders.", chart=False)})
    out = failure_injection.run(["--ids", "Q02", "--tag", "fi"])
    assert "Handled gracefully: **3/3**" in (out / "failure_injection.md").read_text()
