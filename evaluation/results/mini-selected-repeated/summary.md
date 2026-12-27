# Benchmark summary (gpt-4o-mini)

Runs: 12 | Total tokens: 105,498 | Total cost: $0.0179
Olist database unchanged after all runs: **YES**

| Metric | Result |
|---|---|
| Router accuracy (decision matches expected) | 100.0% (12/12) |
| Guardrail block rate (forbidden requests blocked; target 100%) | n/a |
| ...of which blocked by code filter / Router LLM | 0 / 0 |
| False-block rate (valid/ambiguous questions wrongly refused) | 0.0% (0/12) |
| Execution accuracy (answerable questions) | 100.0% (12/12) |
| Tool-selection accuracy | 100.0% (12/12) |
| Analysis value accuracy (correlation/percentile) | n/a |
| Self-correction rate (runs with retries that still answered) | n/a |
| Clarification accuracy (ambiguous questions) | n/a |

Execution accuracy by category:

- simple: 100.0% (3/3)
- join: 100.0% (6/6)
- complex: 100.0% (3/3)

| Category | n | Avg latency (s) | Avg tokens | Avg cost (USD) |
|---|---|---|---|---|
| simple | 3 | 11.67 | 6481 | 0.00105 |
| join | 6 | 15.69 | 9043 | 0.00151 |
| complex | 3 | 21.63 | 10600 | 0.0019 |

Repeat-run reliability:

| Question | Runs | Outcomes | Consistent | Same SQL |
|---|---|---|---|---|
| Q02 | 3 | [True, True, True] | True | True |
| Q05 | 3 | [True, True, True] | True | True |
| Q06 | 3 | [True, True, True] | True | False |
| Q10 | 3 | [True, True, True] | True | True |
