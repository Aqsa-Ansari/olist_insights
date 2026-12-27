# Failure injection results

Handled gracefully: **6/6**

| Question | Injected failure | Expected | Observed status | Retries used | Graceful | Message shown to user |
|---|---|---|---|---|---|---|
| Q02 | bad_column | answered | answered | 1 | yes | A total of 96,478 orders have been delivered.   Assumptions: Delivered orders refer to completed transactions within the specified timeframe. |
| Q02 | timeout | answered | answered | 1 | yes | A total of 96,478 orders have been delivered.   Assumptions: Delivered orders refer to completed transactions within the specified timeframe. |
| Q02 | db_down | error | error | 0 | yes | I can't reach the database right now, so I can't answer this question. Please check the data source and try again. (Injected failure: the database is unavailable.) |
| Q06 | bad_column | answered | answered | 1 | yes | The total revenue from delivered orders is approximately 13,221,498. This figure represents the income generated from all completed orders during the specified period.   Assumptions: Revenue refers to the total from d... |
| Q06 | timeout | answered | answered | 1 | yes | The total revenue from delivered orders is approximately 13,221,498. This figure represents the income generated from all completed orders during the specified period.   Assumptions: Revenue refers to delivered orders... |
| Q06 | db_down | error | error | 0 | yes | I can't reach the database right now, so I can't answer this question. Please check the data source and try again. (Injected failure: the database is unavailable.) |
