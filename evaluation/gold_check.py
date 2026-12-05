"""Run every gold SQL on YOUR real database and save the results for manual verification.

    python evaluation/gold_check.py
Output: evaluation/results/gold_review.md  (open it, sanity-check the numbers, tick them off)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from evaluation.common import load_benchmark, md_escape  # noqa: E402
from app import config  # noqa: E402
from app.db import execute_readonly  # noqa: E402
from evaluation.scoring import gold_scalar_value  # noqa: E402


def main() -> None:
    out = ["# Gold SQL review", "", "Check each result looks sensible, then mark it verified.", ""]
    for b in load_benchmark():
        if not b.get("gold_sql"):
            continue
        out += [f"## {b['id']} ({b['category']}): {b['question']}", "", "```sql", b["gold_sql"], "```", ""]
        try:
            df, trunc, _ = execute_readonly(b["gold_sql"])
            out.append(f"Rows: {len(df)}{' (truncated)' if trunc else ''}. First rows:")
            out += ["", "```", df.head(8).to_string(index=False), "```", ""]
            if b.get("gold_scalar"):
                out.append(f"Gold analysis value ({b['gold_scalar']['op']}): {gold_scalar_value(df, b['gold_scalar'])}")
        except Exception as e:  # noqa: BLE001
            out.append(f"**ERROR**: {md_escape(e)}")
        out += ["", "- [ ] verified", ""]
    config.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = config.RESULTS_DIR / "gold_review.md"
    path.write_text("\n".join(out), encoding="utf-8")
    print("Wrote", path)


if __name__ == "__main__":
    main()
