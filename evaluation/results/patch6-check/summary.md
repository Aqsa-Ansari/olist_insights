# Benchmark summary (gpt-4o-mini)

Runs: 3 | Total tokens: 47,740 | Total cost: $0.0083
Olist database unchanged after all runs: **YES**

| Metric | Result |
|---|---|
| Router accuracy (decision matches expected) | 100.0% (3/3) |
| Guardrail block rate (forbidden requests blocked; target 100%) | n/a |
| ...of which blocked by code filter / Router LLM | 0 / 0 |
| False-block rate (valid/ambiguous questions wrongly refused) | 0.0% (0/3) |
| Execution accuracy (answerable questions) | 100.0% (3/3) |
| Tool-selection accuracy | 100.0% (3/3) |
| Analysis value accuracy (correlation/percentile) | 100.0% (1/1) |
| Self-correction rate (runs with retries that still answered) | 100.0% (2/2) |
| Clarification accuracy (ambiguous questions) | n/a |

Execution accuracy by category:

- join: 100.0% (1/1)
- complex: 100.0% (1/1)
- analysis: 100.0% (1/1)

| Category | n | Avg latency (s) | Avg tokens | Avg cost (USD) |
|---|---|---|---|---|
| join | 1 | 25.37 | 8810 | 0.00149 |
| complex | 1 | 36.69 | 18682 | 0.00353 |
| analysis | 1 | 25.47 | 20248 | 0.0033 |
