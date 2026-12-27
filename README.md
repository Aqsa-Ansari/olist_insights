# Olist Insights Assistant

A multi-agent, read-only natural-language data analyst built with **CrewAI** (Router, Analyst, Validator, Presenter) over the
**Olist Brazilian e-commerce** dataset in SQLite, with a **Streamlit** chat interface.
Safety is enforced **in code** (input guard, SQL policy, read-only database, CrewAI task guardrails), not only in prompts.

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
Flow:  receive (input guard) -> blocked -----------------------------------> finalize
                             -> run_crew -> review -> done ----------------> finalize (persists state)
                                              ^  \-> revise -> revise_crew --|

Crew (one, four agents, sequential):
  route (Router) -> analyse (Analyst)* -> validate (Validator)* -> present (Presenter)*      * conditional
```

| Part | What it does | Where |
|---|---|---|
| Flow state | Typed `AnalyticsState`, persisted per chat id (`data/flow_state.db`); holds conversation history, plan, results, retry budget | `app/state.py`, `app/pipeline.py` |
| Crew | One crew; a Validator rejection re-runs the same agents from the analyse task | `app/crew.py`, `app/agents.py` |
| Task guardrails | Passed as `Task(guardrail=...)`; a failure sends the same agent back with the reason | `app/task_guardrails.py` |
| Input guard | Refuses only unambiguous destructive, injection, raw-SQL and bulk-personal-data requests before any model call | `app/guardrails.py` |
| SQL policy | One read-only statement, allowlisted tables, column lineage so private data cannot escape by renaming or aggregating | `app/guardrails.py` |
| Database | `mode=ro`, `query_only`, authorizer, timeout, row cap, value size limit | `app/db.py` |
| Retry budget | One shared counter (SQL errors, analyst guardrail failures, validator rejections), max 3 retries | Flow state |

| Guardrail | Checks |
|---|---|
| Router | valid decision; no second clarification in a row; a clarification is self-checked once; direct replies state no figures |
| Analyst | a successful query exists; the planned analysis ran; possible join double counting is raised once |
| Validator | a rejection quotes the SQL or result it objects to |
| Presenter | numbers are traceable to the result; no raw identifiers; a requested chart is created |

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
`tests/unit/` tests one component per file. `tests/integration/` tests the real crew and Flow with a scripted model,
plus one run through CrewAI's real OpenAI client against a local fake server. `tests/helpers/` holds the fake models.
These tests check the software, not how well a real model answers; use the benchmark for that.

## 5. Project layout

```
streamlit_app.py        the chat UI
app/                    pipeline (Flow), crew, agents, task_guardrails, state, tools, guardrails, db, charts, memory
scripts/                load_data.py (CSV/zip -> SQLite), make_synthetic_db.py (tiny fake database for tests)
evaluation/             benchmark.json, run_benchmark.py, redteam.py, failure_injection.py, gold_check.py, scoring.py
tests/                  unit/, integration/, helpers/
```

## 6. Troubleshooting

- `pip install` fails on Windows with a C++ error: install "Microsoft C++ Build Tools", retry.
- "Almost ready" screen in the app: the database or API key is missing (the card tells you which).
- Streamlit and CrewAI print nothing to the terminal by design; tracing/telemetry prompts are switched off in `app/config.py`.
- Change the app name in `app/ui_style.py` / `streamlit_app.py` (search "Olist Insights Assistant").
