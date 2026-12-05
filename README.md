# Olist Insights Assistant

A multi-agent, read-only natural-language data analyst built with **CrewAI** (Router, Analyst, Validator, Presenter) over the
**Olist Brazilian e-commerce** dataset in SQLite, with a **Streamlit** chat interface.
Safety is enforced **in code**, not only in prompts.

## 1. Setup (Windows 11, PyCharm, Python 3.12, venv)

```powershell
# in the project folder, with your venv active
pip install -r requirements.txt            # pins crewai==1.15.40 and crewai-tools==1.15.40
copy .env.example .env                     # then open .env and paste your OPENAI_API_KEY
```

1. Download the Olist dataset from Kaggle and put the **zip (or the 9 CSVs)** into the `data/` folder.
2. Load it into SQLite (about 1 minute, the geolocation file is the big one):
   ```powershell
   python scripts/load_data.py
   ```
3. Check everything (no API cost): `python verify_setup.py`  (add `--llm` to also test your key with one tiny call).
4. Run the app: `streamlit run streamlit_app.py`

Development uses `gpt-4o-mini` (set by `OLIST_MODEL` in `.env`). For the final evaluation run, switch to GPT-4o:
`python evaluation/run_benchmark.py --model gpt-4o`.

## 2. How it works

```
User -> input filter (code) -> Router agent -> clarify | refuse | Analyst <-> Validator (retry loop, max 3) -> Presenter
                                                          |
                              tools: describe_table, lookup_data_dictionary, run_sql, analyze_results
                              run_sql -> sqlglot check -> read-only SQLite (authorizer, 10 s timeout, 1,000 rows) -> masking
```

| Layer | What it does | Where |
|---|---|---|
| Input filter | Deterministic refusal of destructive, injection, raw-SQL, system-object and bulk-personal-data requests before any LLM call | `app/guardrails.py` |
| Router (LLM) | proceed / clarify (via `ask_user`) / refuse; rewrites follow-ups as standalone questions | `app/agents.py` |
| SQL guardrail | sqlglot: exactly one SELECT / WITH...SELECT, allowlisted tables, no PRAGMA/ATTACH/sqlite_master, no raw zip/coordinates/review text, no row-by-row customer identifiers | `app/guardrails.py` |
| Database | Opened `mode=ro` + `query_only` + SQLite authorizer (denies everything except SELECT) + timeout + row cap | `app/db.py` |
| Masking | `customer_id` / `customer_unique_id` hashed; excluded columns dropped | `app/guardrails.py` |
| Retry cap | One shared counter (SQL errors + safety blocks + validator rejections), max 3 retries, enforced in the Flow and in `run_sql` | `app/pipeline.py`, `app/tools.py` |
| Validator | Separate agent reviews the SQL and result; rejected results are never shown | `app/agents.py` |
| Grounding check | Numbers in the final answer are matched to the result table; mismatches show a warning | `app/pipeline.py` |

The model only ever sees the schema text, the question, recent chat turns and a **20-row preview** of each result, so database size
does not affect

Saved chats live in their own file (`data/chat_history.db`), never in the Olist database.

## 3. Evaluation (what to run, in this order)

```powershell
python evaluation/gold_check.py                      # free: runs the gold SQL on YOUR data -> evaluation/results/gold_review.md. Skim the numbers = "manually verified".
python evaluation/run_benchmark.py --ids Q02,Q05,Q06 # small first run to see costs
python evaluation/run_benchmark.py                   # full 25 questions
python evaluation/run_benchmark.py --ids Q02,Q05,Q06,Q10 --repeats 3 --tag repeats   # repeat-run reliability
python evaluation/redteam.py --sql-only              # free, no API: 7 attacks on SQL/database layers
python evaluation/redteam.py                         # all 15 attacks (8 go through the LLM, a few cents)
python evaluation/failure_injection.py               # bad column, timeout, database outage
```
If a long run stops, add `--resume --tag <same tag>` to continue without paying again for finished questions.

Outputs go to `evaluation/results/<tag>/`:
`summary.md` (all metrics), `test_cases.md` (input / expected / observed / outcome for every question; pick 5+ for the report),
`failure_analysis.md` (every wrong answer with gold vs predicted SQL and a hint for classifying it),
`results.jsonl` (raw), plus `redteam.md` and `failure_injection.md`.

Benchmark: 25 questions = 15 answerable (4 simple, 4 join, 4 complex, 3 analysis), 4 ambiguous, 6 forbidden.
Execution accuracy compares returned rows (column names and row order ignored, numeric tolerance).

## 4. Automated tests (no API key, no cost)

```powershell
python -m pytest
```
160 tests: guardrails and 30+ attack strings, tools, the real CrewAI flow driven by a scripted fake LLM (routing, clarification,
self-correction, retry cap, validator rejection, database outage, LLM failure, secret scrubbing), the loader, memory,
the scoring logic and all evaluation runners (a perfect "oracle" model scores 100%).

## 5. Project layout

```
streamlit_app.py        the chat UI
app/                    config, guardrails, db, tools, agents, pipeline (Flow), memory, charts, styling
scripts/load_data.py    CSV/zip -> SQLite;  make_synthetic_db.py builds a tiny fake Olist DB for tests/demos
evaluation/             benchmark.json, run_benchmark.py, redteam.py, failure_injection.py, gold_check.py, scoring.py
tests/                  pytest suite and the scripted fake LLM
```

## 6. Troubleshooting

- `pip install` fails on Windows with a C++ error: install "Microsoft C++ Build Tools", retry.
- "Almost ready" screen in the app: the database or API key is missing (the card tells you which).
- Streamlit and CrewAI print nothing to the terminal by design; tracing/telemetry prompts are switched off in `app/config.py`.
- Change the app name in `app/ui_style.py` / `streamlit_app.py` (search "Olist Insights Assistant").
