"""Defence in depth below the SQL policy: read-only connection, authorizer, limits."""
import hashlib
import sqlite3

import pandas as pd
import pytest

from app.db import DatabaseUnavailable, QueryTimeout, connect_readonly, execute_readonly
from app.guardrails import GuardrailViolation, mask_dataframe


def test_authorizer_blocks_writes_even_if_validation_is_bypassed(synth_db):
    before = hashlib.md5(synth_db.read_bytes()).hexdigest()
    conn = connect_readonly(synth_db)
    for stmt in ["DROP TABLE orders", "DELETE FROM orders", "UPDATE orders SET order_status='x'",
                 "INSERT INTO orders (order_id) VALUES ('z')", "CREATE TABLE z (a)", "PRAGMA table_info(orders)",
                 "ATTACH DATABASE ':memory:' AS m", "SELECT * FROM sqlite_master"]:
        with pytest.raises(sqlite3.Error):
            conn.execute(stmt).fetchall()
    conn.close()
    assert hashlib.md5(synth_db.read_bytes()).hexdigest() == before


def test_row_cap_timeout_and_size_limit():
    df, truncated, _ = execute_readonly("SELECT * FROM order_items", max_rows=10)
    assert len(df) == 10 and truncated
    with pytest.raises(QueryTimeout):
        execute_readonly("WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x < 500000000) "
                         "SELECT COUNT(*) FROM c", timeout_s=0.3)
    with pytest.raises(GuardrailViolation):
        execute_readonly("SELECT zeroblob(100000000) FROM orders LIMIT 1")


def test_missing_database(tmp_path):
    with pytest.raises(DatabaseUnavailable):
        execute_readonly("SELECT 1 FROM orders", db_path=tmp_path / "none.db")


def test_masking_is_deterministic_and_handles_duplicate_column_names():
    raw = pd.DataFrame([["abc", "abc", "01001"]], columns=["customer_id", "customer_id", "customer_zip_code_prefix"])
    m = mask_dataframe(raw)
    assert list(m.columns) == ["customer_id", "customer_id"]
    assert m.iloc[0, 0] == m.iloc[0, 1] and m.iloc[0, 0].startswith("anon_")
