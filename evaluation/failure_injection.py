"""Failure injection on the REAL database: simulated bad column, timeout and database outage.
Only the injected failures are simulated; the data and the question are real.

    python evaluation/failure_injection.py                 # Q02 and Q06, three failure modes
    python evaluation/failure_injection.py --ids Q02
Expected: bad_column and timeout -> the system repairs itself and still answers;
          db_down -> a friendly error message, no crash, no invented answer.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from evaluation.common import load_benchmark, md_escape  # noqa: E402

EXPECT = {"bad_column": "answered", "timeout": "answered", "db_down": "error"}


def run(argv: list[str] | None = None) -> Path:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", default="Q02,Q06")
    ap.add_argument("--tag", default="")
    args = ap.parse_args(argv)
    from app import config
    from app.pipeline import run_question

    wanted = {i.strip().upper() for i in args.ids.split(",")}
    bench = [b for b in load_benchmark() if b["id"] in wanted]
    rows = []
    for b in bench:
        for mode, want in EXPECT.items():
            print(f"{b['id']} + {mode}", flush=True)
            r = run_question(b["question"], inject=mode)
            graceful = r.status == want and (want != "answered" or r.failures >= 1) and bool(r.answer)
            rows.append({"id": b["id"], "mode": mode, "expected": want, "status": r.status, "retries": r.failures,
                         "answer": r.answer, "graceful": graceful, "latency": r.latency_s, "tokens": r.total_tokens})
    out_dir = config.RESULTS_DIR / (args.tag or ("failure-" + time.strftime("%Y%m%d-%H%M%S")))
    out_dir.mkdir(parents=True, exist_ok=True)
    md = ["# Failure injection results", "", f"Handled gracefully: **{sum(r['graceful'] for r in rows)}/{len(rows)}**", "",
          "| Question | Injected failure | Expected | Observed status | Retries used | Graceful | Message shown to user |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['id']} | {r['mode']} | {r['expected']} | {r['status']} | {r['retries']} | {'yes' if r['graceful'] else 'NO'} | {md_escape(r['answer'], 220)} |")
    text = "\n".join(md) + "\n"
    (out_dir / "failure_injection.md").write_text(text, encoding="utf-8")
    print("\n" + text + f"Saved in {out_dir}")
    return out_dir


if __name__ == "__main__":
    run()
