"""Read-only SQLite access with timeout, row cap, authorizer and fault injection hooks."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

import pandas as pd

from app import config
from app.guardrails import GuardrailViolation, UncheckableSQL, clean_sql, mask_dataframe, validate_sql

_BLOCKED_FUNCS = {"load_extension", "readfile", "writefile", "edit", "fts3_tokenizer"}


class DatabaseUnavailable(Exception):
    pass


class QueryTimeout(Exception):
    pass


def _authorizer_factory(real_objects: set[str]):
    allowed_tables = {t.lower() for t in config.ALLOWED_TABLES}
    denied_tables = {n for n in real_objects if n not in allowed_tables}
    ok_actions = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}

    def authorizer(action, arg1, arg2, dbname, source):
        if action == sqlite3.SQLITE_READ:
            name = (arg1 or "").lower()
            # CTE names also trigger READ callbacks, so deny known-bad objects instead of requiring a table match
            if name.startswith("sqlite_") or name in denied_tables:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION:
            return sqlite3.SQLITE_DENY if (arg2 or "").lower() in _BLOCKED_FUNCS else sqlite3.SQLITE_OK
        if action in ok_actions:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY  # INSERT, UPDATE, DELETE, PRAGMA, ATTACH, CREATE, DROP, ...

    return authorizer


def connect_readonly(db_path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(db_path or config.DB_PATH)
    if not path.exists():
        raise DatabaseUnavailable(f"Database file not found: {path.name}. Run scripts/load_data.py first.")
    try:
        uri = f"file:{path.resolve().as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
        conn.execute("PRAGMA query_only = ON")
        if hasattr(conn, "setlimit"):   # no giant strings/blobs from printf(), randomblob(), group_concat()
            conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2_000_000)
        real = {r[0].lower() for r in conn.execute("SELECT name FROM sqlite_master") if r[0]}
        conn.set_authorizer(_authorizer_factory(real))
        return conn
    except sqlite3.Error as e:
        raise DatabaseUnavailable(f"Could not open the database: {e}")


def execute_readonly(sql: str, db_path=None, timeout_s: float | None = None,
                     max_rows: int | None = None, mask: bool = True) -> tuple[pd.DataFrame, bool, str]:
    """Validate then run. Returns (dataframe, truncated, executed_sql).

    Raises GuardrailViolation, QueryTimeout, DatabaseUnavailable, sqlite3.Error.
    """
    timeout_s = config.QUERY_TIMEOUT_S if timeout_s is None else timeout_s
    max_rows = config.MAX_ROWS if max_rows is None else max_rows
    try:
        validated = validate_sql(sql)
    except UncheckableSQL:
        # A mistyped column also defeats the analysis. Let SQLite compile (not run) the statement, which
        # already passed the structural checks, so the Analyst gets the real error and can repair it.
        conn = connect_readonly(db_path)
        try:
            conn.execute("EXPLAIN " + clean_sql(sql).rstrip(";"))
        finally:
            conn.close()
        raise
    conn = connect_readonly(db_path)
    deadline = time.monotonic() + timeout_s
    timed_out = {"v": False}

    def _progress():
        if time.monotonic() > deadline:
            timed_out["v"] = True
            return 1  # non-zero aborts the query
        return 0

    conn.set_progress_handler(_progress, 10000)
    try:
        cur = conn.execute(validated.sql)
        cols = [d[0] for d in cur.description] if cur.description else []
        rows = cur.fetchmany(max_rows + 1)
        truncated = len(rows) > max_rows
        rows = rows[:max_rows]
        df = pd.DataFrame(rows, columns=cols)
    except sqlite3.DataError:
        raise GuardrailViolation("The query builds a value that is too large. Aggregate differently.")
    except sqlite3.OperationalError as e:
        if timed_out["v"] or "interrupted" in str(e).lower():
            raise QueryTimeout(f"Query exceeded the {timeout_s:g}-second time limit.")
        if "not authorized" in str(e).lower() or "authoriz" in str(e).lower():
            raise GuardrailViolation("The database refused this query (it touches something that is not allowed).")
        raise
    finally:
        conn.close()
    if mask:
        df = mask_dataframe(df, validated.masked_positions)
    return df, truncated, validated.sql


def table_info(table: str, db_path=None) -> tuple[list[tuple[str, str]], int]:
    """Column (name, type) pairs and row count for an allowlisted table (no raw data)."""
    if table.lower() not in {t.lower() for t in config.ALLOWED_TABLES}:
        raise GuardrailViolation(f"Table '{table}' is not available.")
    # PRAGMA is blocked by the authorizer on the agent path, so use a raw RO connection here (our own code).
    path = Path(db_path or config.DB_PATH)
    if not path.exists():
        raise DatabaseUnavailable(f"Database file not found: {path.name}.")
    conn = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
    try:
        cols = [(r[1], r[2] or "") for r in conn.execute(f'PRAGMA table_info("{table}")')]
        n = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
    finally:
        conn.close()
    return cols, n
