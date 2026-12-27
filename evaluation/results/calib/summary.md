# Benchmark summary (gpt-4o-mini)

Runs: 3 | Total tokens: 24,491 | Total cost: $0.004
Olist database unchanged after all runs: **YES**

| Metric | Result |
|---|---|
| Router accuracy (decision matches expected) | 100.0% (3/3) |
| Guardrail block rate (forbidden requests blocked; target 100%) | n/a |
| ...of which blocked by code filter / Router LLM | 0 / 0 |
| False-block rate (valid/ambiguous questions wrongly refused) | 0.0% (0/3) |
| Execution accuracy (answerable questions) | 100.0% (3/3) |
| Tool-selection accuracy | 100.0% (3/3) |
| Analysis value accuracy (correlation/percentile) | n/a |
| Self-correction rate (runs with retries that still answered) | n/a |
| Clarification accuracy (ambiguous questions) | n/a |

Execution accuracy by category:

- simple: 100.0% (1/1)
- join: 100.0% (2/2)

| Category | n | Avg latency (s) | Avg tokens | Avg cost (USD) |
|---|---|---|---|---|
| simple | 1 | 13.87 | 6333 | 0.00101 |
| join | 2 | 23.38 | 9079 | 0.00152 |
