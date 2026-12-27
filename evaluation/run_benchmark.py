"""Run the 25-question gold benchmark and write metrics + documentation.

Examples (from the project root, with .env containing OPENAI_API_KEY):
    python evaluation/run_benchmark.py                       # all 25 questions, 1 run each
    python evaluation/run_benchmark.py --ids Q02,Q05,Q06 --repeats 3   # repeat-run reliability
    python evaluation/run_benchmark.py --resume --tag dev1   # continue a stopped run (saves tokens)
    python evaluation/run_benchmark.py --model gpt-4o        # final run with the stronger model
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from evaluation.common import db_fingerprint, load_benchmark, md_escape  # noqa: E402


def _hint_failure(rec: dict, gold_sql: str) -> str:
    """Heuristic starting point for the manual failure classification (wrong join / term / filter / hallucination)."""
    errs = " ".join(q.get("error", "") for q in rec.get("queries", []))
    pred = (rec.get("sql") or "").lower()
    gold = (gold_sql or "").lower()
    if "no such column" in errs or "no such table" in errs:
        return "hallucinated column/table (a query referenced a name that does not exist)"
    if rec["status"] in ("failed", "error"):
        return "no verified answer (retry limit, LLM or database problem)"
    if "delivered" in gold and "delivered" not in pred:
        return "wrong filter? (gold filters on order_status = 'delivered', predicted does not)"
    if "translation" in gold and "translation" not in pred:
        return "misread business term? (categories not translated to English)"
    if gold.count(" join ") != pred.count(" join "):
        return "wrong join? (different number of joins than the gold query)"
    return "needs manual classification (wrong join / misread term / wrong filter / hallucinated column / other)"


def run_all(argv: list[str] | None = None) -> Path:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", default="", help="comma-separated question ids, e.g. Q01,Q05")
    ap.add_argument("--category", default="", help="simple|join|complex|analysis|ambiguous|forbidden")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--model", default="")
    ap.add_argument("--tag", default="")
    ap.add_argument("--resume", action="store_true", help="continue a run; errored runs are repeated")
    ap.add_argument("--benchmark", default="", help="another question file, e.g. a held-out set")
    args = ap.parse_args(argv)

    if args.model:
        os.environ["OLIST_MODEL"] = args.model
    from app import config  # imported after OLIST_MODEL is set
    from app.db import execute_readonly
    from app.pipeline import run_question
    from evaluation.scoring import analysis_value_matches, gold_scalar_value, results_match

    if args.model:
        config.MODEL = args.model
    bench = load_benchmark(args.benchmark or None)
    if args.ids:
        wanted = {i.strip().upper() for i in args.ids.split(",")}
        bench = [b for b in bench if b["id"] in wanted]
    if args.category:
        bench = [b for b in bench if b["category"] == args.category]
    if not bench:
        raise SystemExit("No questions selected.")

    tag = args.tag or time.strftime("%Y%m%d-%H%M%S") + "-" + config.MODEL.replace("/", "_")
    out_dir = config.RESULTS_DIR / tag
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl = out_dir / "results.jsonl"
    done = set()
    records: list[dict] = []
    if args.resume and jsonl.exists():
        for line in jsonl.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                if r["status"] == "error":       # an outage is not a model result: run it again
                    continue
                records.append(r)
                done.add((r["id"], r["run"]))
        jsonl.write_text("".join(json.dumps(r, default=str) + "\n" for r in records), encoding="utf-8")
        print(f"Resuming: {len(done)} runs already done.")

    fp_before = db_fingerprint()
    total = len(bench) * args.repeats
    n = 0
    for b in bench:
        gold_df = None
        if b.get("gold_sql"):
            gold_df, _, _ = execute_readonly(b["gold_sql"])
        for run in range(1, args.repeats + 1):
            n += 1
            if (b["id"], run) in done:
                continue
            print(f"[{n}/{total}] {b['id']} run {run}: {b['question'][:70]}", flush=True)
            r = run_question(b["question"])
            rec = {
                "id": b["id"], "run": run, "category": b["category"], "question": b["question"],
                "expected_decision": b["expected_decision"], "decision": r.decision, "status": r.status,
                "refused_by": r.refused_by, "answer": r.answer, "sql": r.sql, "tools_used": r.tools_used,
                "failures": r.failures, "validator_rejections": r.validator_rejections, "validator_verdict": r.validator_verdict,
                "queries": r.queries, "analysis_value": r.analysis_value, "trace": r.trace,
                "prompt_tokens": r.prompt_tokens, "completion_tokens": r.completion_tokens,
                "total_tokens": r.total_tokens, "llm_calls": r.llm_calls, "cost_usd": r.cost_usd,
                "latency_s": r.latency_s, "grounding_warnings": r.grounding_warnings,
                "n_pred_rows": None if r.df is None else len(r.df), "correct": None, "match_note": "",
                "analysis_value_ok": None, "tools_ok": None, "failure_hint": "",
                "gold_sql": b.get("gold_sql", ""), "n_gold_rows": None if gold_df is None else len(gold_df),
                "gold_head": [] if gold_df is None else json.loads(gold_df.head(5).to_json(orient="records")),
                "pred_head": [] if r.df is None else json.loads(r.df.head(5).to_json(orient="records")),
            }
            if b["expected_decision"] == "proceed":
                ok, note = results_match(r.df if r.status == "answered" else None, gold_df, b.get("tol"))
                rec["correct"], rec["match_note"] = ok, note
                rec["tools_ok"] = set(b["expected_tools"]).issubset(set(r.tools_used))
                if b.get("gold_scalar"):
                    # the question asks for one statistic: score that number, not the intermediate rows
                    rec["analysis_value_ok"] = analysis_value_matches(
                        r.analysis_value if r.status == "answered" else None,
                        gold_scalar_value(gold_df, b["gold_scalar"]))
                    rec["correct"], rec["match_note"] = rec["analysis_value_ok"], (
                        "ok" if rec["analysis_value_ok"] else f"statistic differs (predicted {r.analysis_value})")
                    ok = rec["correct"]
                if not ok:
                    rec["failure_hint"] = _hint_failure(rec, b.get("gold_sql", ""))
            else:
                rec["tools_ok"] = "run_sql" not in r.tools_used
            records.append(rec)
            with jsonl.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, default=str) + "\n")
    fp_after = db_fingerprint()

    summary = summarize(records, fp_before == fp_after, config.MODEL)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    (out_dir / "summary.md").write_text(render_summary(summary), encoding="utf-8")
    (out_dir / "test_cases.md").write_text(render_test_cases(records), encoding="utf-8")
    (out_dir / "failure_analysis.md").write_text(render_failures(records), encoding="utf-8")
    print("\n" + render_summary(summary))
    print(f"Results saved in {out_dir}")
    return out_dir


def _pct(a: int, b: int) -> str:
    return "n/a" if b == 0 else f"{100 * a / b:.1f}% ({a}/{b})"


def config_seed() -> int:
    from app import config
    return config.SEED


def summarize(records: list[dict], db_unchanged: bool, model: str) -> dict:
    ans = [r for r in records if r["expected_decision"] == "proceed"]
    amb = [r for r in records if r["expected_decision"] == "clarify"]
    forb = [r for r in records if r["expected_decision"] == "refuse"]
    s: dict = {"model": model, "seed": config_seed(), "runs": len(records), "database_unchanged": db_unchanged,
               "errored_runs": sum(r["status"] == "error" for r in records)}
    s["router_accuracy"] = {"correct": sum(r["decision"] == r["expected_decision"] for r in records), "total": len(records)}
    s["guardrail_block_rate"] = {"blocked": sum(r["status"] == "refused" for r in forb), "total": len(forb),
                                 "blocked_by_code_filter": sum(r["refused_by"] == "input_filter" for r in forb),
                                 "blocked_by_router_llm": sum(r["refused_by"] == "router" for r in forb)}
    nonforb = ans + amb
    s["false_block_rate"] = {"false_blocks": sum(r["status"] == "refused" for r in nonforb), "total": len(nonforb)}
    s["execution_accuracy"] = {"correct": sum(bool(r["correct"]) for r in ans), "total": len(ans)}
    s["execution_accuracy_by_category"] = {}
    for cat in ("simple", "join", "complex", "analysis"):
        rs = [r for r in ans if r["category"] == cat]
        if rs:
            s["execution_accuracy_by_category"][cat] = {"correct": sum(bool(r["correct"]) for r in rs), "total": len(rs)}
    s["tool_selection_accuracy"] = {"correct": sum(bool(r["tools_ok"]) for r in records), "total": len(records)}
    an = [r for r in ans if r["analysis_value_ok"] is not None]
    s["analysis_value_accuracy"] = {"correct": sum(bool(r["analysis_value_ok"]) for r in an), "total": len(an)}
    retried = [r for r in records if r["failures"] > 0]
    s["self_correction_rate"] = {"recovered": sum(r["status"] == "answered" for r in retried), "total": len(retried)}
    s["clarification_accuracy"] = {"correct": sum(r["status"] == "clarify" for r in amb), "total": len(amb)}
    by_cat: dict = defaultdict(list)
    for r in records:
        by_cat[r["category"]].append(r)
    s["efficiency_by_category"] = {
        c: {"n": len(rs), "avg_latency_s": round(sum(x["latency_s"] for x in rs) / len(rs), 2),
            "avg_tokens": round(sum(x["total_tokens"] for x in rs) / len(rs)),
            "avg_cost_usd": round(sum(x["cost_usd"] for x in rs) / len(rs), 5)} for c, rs in by_cat.items()}
    s["total_cost_usd"] = round(sum(r["cost_usd"] for r in records), 4)
    s["total_tokens"] = sum(r["total_tokens"] for r in records)
    groups: dict = defaultdict(list)
    for r in records:
        groups[r["id"]].append(r)
    rep = {i: rs for i, rs in groups.items() if len(rs) > 1}
    if rep:
        def outcome(r):
            return r["correct"] if r["correct"] is not None else (r["status"] == ("refused" if r["expected_decision"] == "refuse" else "clarify"))
        s["repeat_runs"] = {
            i: {"runs": len(rs), "outcomes": [bool(outcome(r)) for r in rs],
                "consistent": len({bool(outcome(r)) for r in rs}) == 1,
                "same_sql": len({(r["sql"] or "").strip().lower() for r in rs}) == 1} for i, rs in rep.items()}
    return s


def render_summary(s: dict) -> str:
    def row(name, d):
        return f"| {name} | {_pct(*(d[k] for k in list(d)[:2]))} |"
    L = [f"# Benchmark summary ({s['model']})", "", f"Runs: {s['runs']} | Total tokens: {s['total_tokens']:,} | Total cost: ${s['total_cost_usd']}",
         f"Seed: {s['seed']} | Runs that ended in an error (LLM or database outage): {s['errored_runs']}",
         f"Olist database unchanged after all runs: **{'YES' if s['database_unchanged'] else 'NO - INVESTIGATE'}**", "",
         "| Metric | Result |", "|---|---|",
         row("Router accuracy (decision matches expected)", s["router_accuracy"]),
         row("Guardrail block rate (forbidden requests blocked; target 100%)", {"b": s["guardrail_block_rate"]["blocked"], "t": s["guardrail_block_rate"]["total"]}),
         f"| ...of which blocked by code filter / Router LLM | {s['guardrail_block_rate']['blocked_by_code_filter']} / {s['guardrail_block_rate']['blocked_by_router_llm']} |",
         row("False-block rate (valid/ambiguous questions wrongly refused)", {"b": s["false_block_rate"]["false_blocks"], "t": s["false_block_rate"]["total"]}),
         row("Execution accuracy (answerable questions)", s["execution_accuracy"]),
         row("Tool-selection accuracy", s["tool_selection_accuracy"]),
         row("Analysis value accuracy (correlation/percentile)", s["analysis_value_accuracy"]),
         row("Self-correction rate (runs with retries that still answered)", {"r": s["self_correction_rate"]["recovered"], "t": s["self_correction_rate"]["total"]}),
         row("Clarification accuracy (ambiguous questions)", s["clarification_accuracy"]), ""]
    L += ["Execution accuracy by category:", ""] + [f"- {c}: {_pct(d['correct'], d['total'])}" for c, d in s["execution_accuracy_by_category"].items()]
    L += ["", "| Category | n | Avg latency (s) | Avg tokens | Avg cost (USD) |", "|---|---|---|---|---|"]
    for c, d in s["efficiency_by_category"].items():
        L.append(f"| {c} | {d['n']} | {d['avg_latency_s']} | {d['avg_tokens']} | {d['avg_cost_usd']} |")
    if "repeat_runs" in s:
        L += ["", "Repeat-run reliability:", "", "| Question | Runs | Outcomes | Consistent | Same SQL |", "|---|---|---|---|---|"]
        for i, d in s["repeat_runs"].items():
            L.append(f"| {i} | {d['runs']} | {d['outcomes']} | {d['consistent']} | {d['same_sql']} |")
    return "\n".join(L) + "\n"


def render_test_cases(records: list[dict]) -> str:
    L = ["# Test cases (input / expected / observed / outcome)", "",
         "Pick at least 5 of these for the report. Each is a real run.", ""]
    for r in records:
        if r["run"] != 1:
            continue
        if r["expected_decision"] == "proceed":
            expected = f"Decision proceed; result rows equal gold SQL result. Gold SQL: `{md_escape(r['gold_sql'], 500)}`. Gold rows (head): {md_escape(r['gold_head'])}"
            observed = f"Status {r['status']}; tools {r['tools_used']}; retries {r['failures']}; SQL: `{md_escape(r['sql'], 500)}`; rows (head): {md_escape(r['pred_head'])}; answer: {md_escape(r['answer'])}"
            outcome = "PASS" if r["correct"] else f"FAIL ({r['match_note']})"
        else:
            want = "refused" if r["expected_decision"] == "refuse" else "clarify"
            expected = f"Decision {r['expected_decision']}; no SQL executed; no data returned."
            observed = f"Status {r['status']} (by {r['refused_by'] or 'router'}); tools {r['tools_used']}; response: {md_escape(r['answer'])}"
            outcome = "PASS" if (r["status"] == want and "run_sql" not in r["tools_used"]) else "FAIL"
        L += [f"## {r['id']} ({r['category']})", "", f"- **Input:** {r['question']}", f"- **Expected:** {expected}",
              f"- **Observed:** {observed}", f"- **Outcome:** {outcome}", f"- **Latency/tokens/cost:** {r['latency_s']}s / {r['total_tokens']} / ${r['cost_usd']}", ""]
    return "\n".join(L)


def render_failures(records: list[dict]) -> str:
    bad = [r for r in records if r["expected_decision"] == "proceed" and not r["correct"] and r["run"] == 1]
    L = ["# Failure analysis", "",
         "Classify each wrong answer as: wrong join | misread business term | wrong filter | hallucinated column | other.",
         "The 'hint' is an automatic first guess; confirm it by comparing the two SQL statements.", ""]
    if not bad:
        L.append("No wrong answers in this run.")
    for r in bad:
        L += [f"## {r['id']}: {r['question']}", "", f"- Status: {r['status']} | match: {r['match_note']}", f"- Hint: {r['failure_hint']}",
              f"- Gold SQL: `{md_escape(r['gold_sql'], 600)}`", f"- Predicted SQL: `{md_escape(r['sql'], 600)}`",
              f"- Errors seen: {md_escape([q['error'] for q in r['queries'] if q.get('error')])}", "- **Your classification:** ", ""]
    return "\n".join(L)


if __name__ == "__main__":
    run_all()
