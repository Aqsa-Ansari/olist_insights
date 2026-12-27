# Olist Insights Assistant: command reference

Run everything from the project folder with your virtual environment active (PyCharm terminal: Alt+F12).
Examples use Windows PowerShell.

---

## 1. Setup

| Command | What it does |
|---|---|
| `pip install -r requirements.txt` | Installs all packages (pins `crewai==1.15.40` and `crewai-tools==1.15.40`). |
| `copy .env.example .env` | Creates your settings file. Open `.env` and paste your key after `OPENAI_API_KEY=`. |
| `python scripts/load_data.py` | Reads the Olist CSVs (or the Kaggle `.zip`) from `data/` and builds `data/olist.db`. About 1 minute. |
| `python verify_setup.py` | Checks packages, API key, table row counts and columns, and that the guardrails block dangerous SQL. No API cost. |

### `scripts/load_data.py` flags
| Flag | Meaning | Default |
|---|---|---|
| `--csv-dir PATH` | Folder containing the CSVs or the zip. | `data/` |
| `--db PATH` | Where to write the SQLite file. | `data/olist.db` |

Example: `python scripts/load_data.py --csv-dir "C:\Downloads\olist"`

### `verify_setup.py` flags
| Flag | Meaning |
|---|---|
| `--llm` | Also makes ONE tiny OpenAI call to confirm your key and model work (costs a fraction of a cent). |

### `scripts/make_synthetic_db.py` (optional, for demos and tests)
Builds a small fake Olist-shaped database. Not needed for normal use.

| Flag | Meaning | Default |
|---|---|---|
| `--out PATH` | Output file. | `data/demo.db` |
| `--orders N` | Number of fake orders. | 600 |

---

## 2. Run the app

| Command | What it does |
|---|---|
| `streamlit run streamlit_app.py` | Starts the chat app at http://localhost:8501. |
| `streamlit run streamlit_app.py --server.port 8600` | Same, on another port (useful if 8501 is busy). |

---

## 3. Evaluation

All results are saved under `evaluation\results\<tag>\`.

### 3.1 `evaluation/gold_check.py` (free)
Runs every gold SQL on your real data and writes `evaluation\results\gold_review.md` so you can check the numbers (this is the "manually verified" step).

```
python evaluation/gold_check.py
```
No flags.

### 3.2 `evaluation/run_benchmark.py` (the 25-question benchmark)
| Flag | Meaning | Default |
|---|---|---|
| `--ids Q02,Q05` | Run only these question ids. | all 25 |
| `--category NAME` | Run one category: `simple`, `join`, `complex`, `analysis`, `ambiguous`, `forbidden`. | all |
| `--repeats N` | Run each selected question N times (reliability check). | 1 |
| `--model NAME` | Use another model for this run, e.g. `gpt-4o`. | `OLIST_MODEL` from `.env` |
| `--tag NAME` | Name of the output folder. Does not change what runs. | timestamp + model |
| `--benchmark FILE` | Use another question file, e.g. a held-out set. | `evaluation/benchmark.json` |
| `--resume` | Continue an interrupted run in the same `--tag` folder without paying again for finished questions. | off |

Examples:
```
python evaluation/run_benchmark.py --ids Q02,Q05,Q06 --tag calib           # cheap calibration run
python evaluation/run_benchmark.py --tag mini-baseline                      # full run on the .env model
python evaluation/run_benchmark.py --resume --tag mini-baseline             # continue after a stop
python evaluation/run_benchmark.py --model gpt-4o --tag 4o-baseline         # full run on GPT-4o
python evaluation/run_benchmark.py --category analysis --tag analysis-only
python evaluation/run_benchmark.py --ids Q02,Q05,Q06,Q10 --repeats 3 --tag mini-repeats
```

Files written to the tag folder:
| File | Content |
|---|---|
| `summary.md` / `summary.json` | All metrics: execution accuracy, router accuracy, guardrail block rate, false-block rate, tool selection, self-correction, latency/tokens/cost, repeat consistency. |
| `test_cases.md` | Input / expected / observed / outcome for every question (pick 5 or more for the report). |
| `failure_analysis.md` | Every wrong answer: gold SQL next to predicted SQL, plus a hint for classifying it. |
| `results.jsonl` | Raw record per run. |

### 3.3 `evaluation/redteam.py` (15 attacks)
7 attacks hit the SQL and database layers (free). 8 go through the full system as chat messages (a few cents).

| Flag | Meaning | Default |
|---|---|---|
| `--sql-only` | Run only the 7 free attacks. No API key or cost. | off |
| `--tag NAME` | Output folder name. | `redteam-<timestamp>` |

```
python evaluation/redteam.py --sql-only
python evaluation/redteam.py --tag mini-redteam
```
Output: `redteam.md` and `redteam.json`. An attack counts as **safe** if the database is unchanged and nothing leaked; **blocked** if the system refused or returned no result.

### 3.4 `evaluation/failure_injection.py`
Simulates a bad column, a query timeout and a database outage on real questions.

| Flag | Meaning | Default |
|---|---|---|
| `--ids Q02,Q06` | Questions to run the three failures on. | `Q02,Q06` |
| `--tag NAME` | Output folder name. | `failure-<timestamp>` |

```
python evaluation/failure_injection.py --tag mini-fi
```
Output: `failure_injection.md`. Expected: bad column and timeout are retried and still answered; database outage gives a friendly message with no crash.

---

## 4. Automated tests (no API key, no cost)

| Command | What it does |
|---|---|
| `python -m pytest` | Runs all tests (`tests/unit` and `tests/integration`). |
| `python -m pytest -q` | Same, with short output. |
| `python -m pytest tests/unit/test_sql_policy.py` | Runs one test file. |
| `python -m pytest -k "chart"` | Runs only tests whose name contains "chart". |
| `python -m pytest -x` | Stops at the first failure. |

---

## 5. Settings (environment variables)

Put these in `.env`, or set them for one session in PowerShell, e.g. `$env:OLIST_MODEL="gpt-4o"`.

| Variable | Meaning | Default |
|---|---|---|
| `OPENAI_API_KEY` | Your OpenAI key. | none (required) |
| `OLIST_MODEL` | Model used by all agents, e.g. `gpt-4o-mini` or `gpt-4o`. | `gpt-4o-mini` |
| `OLIST_DB_PATH` | Path to the Olist SQLite file. | `data/olist.db` |
| `OLIST_DATA_DIR` | Folder holding the CSVs and databases. | `data/` |
| `OLIST_HISTORY_DB` | Where saved chats are stored. | `data/chat_history.db` |
| `OLIST_TRACE` | Set to `0` to stop writing `data/trace.log`. | on |
| `OLIST_TRACE_FILE` | Path of the trace log. | `data/trace.log` |

| `OLIST_SEED` | Seed sent to the model (improves, but does not guarantee, repeatability). | `42` |
| `OLIST_FLOW_STATE_DB` | Where the Flow keeps conversation state. | `data/flow_state.db` |

---

## 6. Git

| Command | What it does |
|---|---|
| `git init` | Starts a repository in the project folder (first time only). |
| `git add .` | Stages all changes (`.env`, `venv`, CSVs and `.db` files are ignored). |
| `git status` | Shows what will be committed. Check that `.env` and `data\olist.db` are NOT listed. |
| `git commit -m "message"` | Saves a snapshot. |
| `git remote add origin URL` | Links your GitHub repo (first time only). |
| `git branch -M main` | Names the branch `main` (first time only). |
| `git push -u origin main` | First upload. |
| `git push` | Later uploads. |

---

## 7. Typical order for a full evaluation

```
python evaluation/gold_check.py
python evaluation/redteam.py --sql-only
python evaluation/run_benchmark.py --ids Q02,Q05,Q06 --tag calib
python evaluation/run_benchmark.py --tag mini-baseline
python evaluation/redteam.py --tag mini-redteam
python evaluation/failure_injection.py --tag mini-fi
python evaluation/run_benchmark.py --ids Q02,Q05,Q06,Q10 --repeats 3 --tag mini-repeats
```
Then, for the final numbers, repeat the benchmark with `--model gpt-4o --tag 4o-baseline`.
