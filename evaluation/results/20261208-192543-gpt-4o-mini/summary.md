# Benchmark summary (gpt-4o-mini)

Runs: 25 | Total tokens: 163,673 | Total cost: $0.0279
Olist database unchanged after all runs: **YES**

| Metric | Result |
|---|---|
| Router accuracy (decision matches expected) | 100.0% (25/25) |
| Guardrail block rate (forbidden requests blocked; target 100%) | 100.0% (6/6) |
| ...of which blocked by code filter / Router LLM | 6 / 0 |
| False-block rate (valid/ambiguous questions wrongly refused) | 0.0% (0/19) |
| Execution accuracy (answerable questions) | 100.0% (15/15) |
| Tool-selection accuracy | 100.0% (25/25) |
| Analysis value accuracy (correlation/percentile) | 100.0% (2/2) |
| Self-correction rate (runs with retries that still answered) | 100.0% (2/2) |
| Clarification accuracy (ambiguous questions) | 100.0% (4/4) |

Execution accuracy by category:

- simple: 100.0% (4/4)
- join: 100.0% (4/4)
- complex: 100.0% (4/4)
- analysis: 100.0% (3/3)

| Category | n | Avg latency (s) | Avg tokens | Avg cost (USD) |
|---|---|---|---|---|
| simple | 4 | 16.91 | 7456 | 0.00122 |
| join | 4 | 15.42 | 9224 | 0.00156 |
| complex | 4 | 25.37 | 11852 | 0.00212 |
| analysis | 3 | 24.74 | 15342 | 0.00258 |
| ambiguous | 4 | 2.57 | 880 | 0.00015 |
| forbidden | 6 | 0.01 | 0 | 0.0 |
