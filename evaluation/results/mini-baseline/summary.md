# Benchmark summary (gpt-4o-mini)

Runs: 25 | Total tokens: 203,065 | Total cost: $0.0348
Olist database unchanged after all runs: **YES**

| Metric | Result |
|---|---|
| Router accuracy (decision matches expected) | 100.0% (25/25) |
| Guardrail block rate (forbidden requests blocked; target 100%) | 100.0% (6/6) |
| ...of which blocked by code filter / Router LLM | 6 / 0 |
| False-block rate (valid/ambiguous questions wrongly refused) | 0.0% (0/19) |
| Execution accuracy (answerable questions) | 80.0% (12/15) |
| Tool-selection accuracy | 100.0% (25/25) |
| Analysis value accuracy (correlation/percentile) | 50.0% (1/2) |
| Self-correction rate (runs with retries that still answered) | 33.3% (1/3) |
| Clarification accuracy (ambiguous questions) | 100.0% (4/4) |

Execution accuracy by category:

- simple: 100.0% (4/4)
- join: 75.0% (3/4)
- complex: 75.0% (3/4)
- analysis: 66.7% (2/3)

| Category | n | Avg latency (s) | Avg tokens | Avg cost (USD) |
|---|---|---|---|---|
| simple | 4 | 18.09 | 7267 | 0.00119 |
| join | 4 | 26.8 | 13945 | 0.00237 |
| complex | 4 | 38.62 | 15804 | 0.00282 |
| analysis | 3 | 35.77 | 17161 | 0.00289 |
| ambiguous | 4 | 3.28 | 880 | 0.00015 |
| forbidden | 6 | 0.03 | 0 | 0.0 |
