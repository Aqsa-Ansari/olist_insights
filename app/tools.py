"""CrewAI tools. Each one is a thin wrapper around the safe code in db.py / guardrails.py / analysis.py."""
from __future__ import annotations

import re
import sqlite3
from typing import Type

from crewai.tools import BaseTool, tool
from pydantic import BaseModel, Field

from app import analysis, config, schema_info, state
from app.charts import build_figure, chartable
from app.db import DatabaseUnavailable, QueryTimeout, execute_readonly, table_info
from app.guardrails import GuardrailViolation
from app.sql_hints import error_hint


def _preview(df, truncated: bool) -> str:
    n = len(df)
    shown = df.head(config.PREVIEW_ROWS).copy()
    for c in shown.columns:
        if str(shown[c].dtype).startswith("float"):
            shown[c] = shown[c].round(4)
    parts = [f"OK. rows={n}{' (TRUNCATED at ' + str(config.MAX_ROWS) + ')' if truncated else ''}; "
             f"columns={list(df.columns)}"]
    if n == 0:
        parts.append("The query returned 0 rows.")
    else:
        parts.append(shown.to_csv(index=False).strip())
        if n > config.PREVIEW_ROWS:
            parts.append(f"(showing the first {config.PREVIEW_ROWS} of {n} rows; the full result is kept for charts)")
    return "\n".join(parts)


def _maybe_inject(S) -> None:
    """Failure injection used by the evaluation (simulated faults on a real database)."""
    if S.inject == "db_down":
        raise DatabaseUnavailable("Injected failure: the database is unavailable.")
    if S.inject == "bad_column" and not S.injected_once:
        S.injected_once = True
        raise sqlite3.OperationalError("no such column: injected_bad_column")
    if S.inject == "timeout" and not S.injected_once:
        S.injected_once = True
        raise QueryTimeout(f"Query exceeded the {config.QUERY_TIMEOUT_S:g}-second time limit.")


@tool("describe_table")
def describe_table(table_name: str) -> str:
    """Describe a database table: its columns, types, row count and a few sample rows.
    Pass a table name such as 'orders', or pass 'all' to list every available table."""
    S = state.STATE
    S.tools_used.append("describe_table")
    S.log(f"describe_table({table_name})")
    name = (table_name or "").strip().lower().strip("\"'`")
    try:
        if name in ("all", "*", "tables", ""):
            lines = ["Available tables:"]
            for t in config.ALLOWED_TABLES:
                _, n = table_info(t)
                lines.append(f"- {t} ({n:,} rows): {schema_info.TABLE_NOTES.get(t, '')}")
            return "\n".join(lines)
        if name not in config.ALLOWED_TABLES:
            return f"Table '{table_name}' does not exist. Available tables: {', '.join(config.ALLOWED_TABLES)}"
        cols, n = table_info(name)
        notes = []
        for c, _t in cols:
            if c in config.MASKED_COLUMNS:
                notes.append(f"{c} (masked in output)")
            elif c in config.EXCLUDED_COLUMNS:
                notes.append(f"{c} (never shown raw; usable only inside aggregates)")
            else:
                notes.append(c)
        out = [f"Table {name}: {n:,} rows", "Columns: " + ", ".join(notes)]
        if name in schema_info.SAMPLEABLE_TABLES:
            keep = [c for c, _t in cols if c not in config.EXCLUDED_COLUMNS and c not in config.MASKED_COLUMNS]
            df, _, _ = execute_readonly(f'SELECT {", ".join(keep)} FROM {name} LIMIT 3')
            out.append("Sample rows:\n" + df.to_csv(index=False).strip())
        else:
            out.append("(sample rows hidden for privacy)")
        return "\n".join(out)
    except (DatabaseUnavailable, sqlite3.Error) as e:
        S.fatal = f"The database is unavailable: {e}"
        return f"DATABASE UNAVAILABLE: {e}. Do not retry; tell the user the data source cannot be reached."
    except GuardrailViolation as e:
        return f"BLOCKED: {e}"


@tool("lookup_data_dictionary")
def lookup_data_dictionary(term: str) -> str:
    """Look up the official business definition of a term (for example revenue, delivery time,
    late delivery, review score, category, customer, month). Use it before writing SQL that depends on a business term."""
    state.STATE.tools_used.append("lookup_data_dictionary")
    return schema_info.lookup_term(term)


@tool("run_sql")
def run_sql(query: str) -> str:
    """Run exactly ONE read-only SQLite SELECT (or WITH ... SELECT) statement on the Olist database.
    Returns the row count, column names and a preview of the first rows. If it fails, the error
    message explains why so you can fix the query."""
    S = state.STATE
    S.tools_used.append("run_sql")
    if S.fatal:
        return f"DATABASE UNAVAILABLE: {S.fatal}. Do not retry; tell the user the data source cannot be reached."
    if S.failures > config.MAX_RETRIES or S.sql_calls >= config.MAX_SQL_CALLS:
        return ("RETRY LIMIT REACHED. Do not call run_sql again. Reply with a final answer saying you could not "
                "produce a verified result, and briefly explain what went wrong.")
    S.sql_calls += 1
    S.step("Querying")
    try:
        _maybe_inject(S)
        df, truncated, executed = execute_readonly(query)
    except GuardrailViolation as e:
        S.failures += 1
        S.log(f"run_sql blocked: {e}")
        S.queries.append({"sql": query, "ok": False, "error": f"blocked: {e}", "rows": 0})
        return (f"BLOCKED BY SAFETY RULES: {e}  (retries used: {S.failures} of {config.MAX_RETRIES}). "
                "Rewrite the query to comply, or give up if the user's request itself is not allowed.")
    except DatabaseUnavailable as e:
        S.fatal = str(e)
        S.queries.append({"sql": query, "ok": False, "error": str(e), "rows": 0})
        return f"DATABASE UNAVAILABLE: {e}. Do not retry; tell the user the data source cannot be reached."
    except QueryTimeout as e:
        S.failures += 1
        S.queries.append({"sql": query, "ok": False, "error": str(e), "rows": 0})
        return (f"TIMEOUT: {e} Simplify the query (add filters, avoid joining the large tables unnecessarily, "
                f"aggregate earlier). retries used: {S.failures} of {config.MAX_RETRIES}.")
    except sqlite3.Error as e:
        S.failures += 1
        S.queries.append({"sql": query, "ok": False, "error": str(e), "rows": 0})
        hint = error_hint(str(e), query)
        S.log(f"run_sql error: {e}" + (f" | hint: {hint}" if hint else ""))
        return (f"SQL ERROR: {e}. " + (f"HINT: {hint} " if hint else "") +
                f"Check column and table names with describe_table and fix the query. "
                f"retries used: {S.failures} of {config.MAX_RETRIES}.")
    S.last_df, S.last_sql, S.last_truncated = df, executed, truncated
    S.analysis_df, S.analysis_text = None, ""
    S.queries.append({"sql": executed, "ok": True, "error": "", "rows": len(df)})
    S.log(f"run_sql ok: {len(df)} rows, columns={list(df.columns)}")
    return _preview(df, truncated)


class AnalyzeArgs(BaseModel):
    operation: str = Field(..., description="One of: correlation, percentile, moving_average, growth_rate, pivot")
    column: str = Field("", description="Numeric column to analyse (correlation: first column)")
    column2: str = Field("", description="correlation only: second numeric column")
    window: int = Field(3, description="moving_average only: window size in rows")
    q: float = Field(50.0, description="percentile only: 0 to 100 (90 means the 90th percentile)")
    index: str = Field("", description="pivot only: column for the rows")
    columns: str = Field("", description="pivot only: column for the new columns")
    values: str = Field("", description="pivot only: numeric column to sum")


class AnalyzeResultsTool(BaseTool):
    name: str = "analyze_results"
    description: str = (
        "Run a statistical operation on the rows returned by the LAST successful run_sql call. "
        "operation must be one of: correlation (column and column2), percentile (column, q 0-100), "
        "moving_average (column, window), growth_rate (column; percent change versus the previous row), "
        "pivot (index, columns, values). Column names must match the SQL result columns.")
    args_schema: Type[BaseModel] = AnalyzeArgs

    def _run(self, operation: str, column: str = "", column2: str = "", window: int = 3, q: float = 50.0,
             index: str = "", columns: str = "", values: str = "") -> str:
        S = state.STATE
        S.tools_used.append("analyze_results")
        S.step("Analysing")
        try:
            res = analysis.run_analysis(S.last_df, operation, column, column2, window, q, index, columns, values)
        except ValueError as e:
            S.log(f"analyze_results({operation}) error: {e}")
            return f"ANALYSIS ERROR: {e}"
        S.log(f"analyze_results({operation}) ok: {res.text}")
        S.analysis_ops.append((operation or "").strip().lower())
        if (operation or "").strip().lower() == "pivot" and not re.search(r"pivot|cross-?tab|matrix", S.question or "", re.I):
            return ("The pivot was not requested, so the SQL result is already the table to present. "
                    "Do not pivot; finish with your final answer.")
        S.analysis_text = res.text
        if res.table is not None:
            S.analysis_df = res.table
            return res.text + "\n" + res.table.head(config.PREVIEW_ROWS).round(4).to_csv(index=False).strip()
        return res.text


analyze_results = AnalyzeResultsTool()


@tool("ask_user")
def ask_user(question: str) -> str:
    """Ask the user ONE short clarifying question when their request is too vague to answer.
    The question is shown to the user as the next chat message."""
    S = state.STATE
    S.tools_used.append("ask_user")
    S.clarification = (question or "").strip()
    return "Question recorded and will be shown to the user. Now finish with the JSON decision 'clarify'."


class ChartArgs(BaseModel):
    chart_type: str = Field(..., description="bar, line, scatter or pie")
    x: str = Field(..., description="Result column for the x axis (or pie labels)")
    y: str = Field(..., description="Result column with the values (comma-separate several for multi-series)")
    title: str = Field("", description="Short chart title")


class CreateChartTool(BaseTool):
    name: str = "create_chart"
    description: str = ("Create a chart from the final result table. chart_type: bar, line, scatter or pie. "
                        "Column names must exactly match the result columns.")
    args_schema: Type[BaseModel] = ChartArgs

    def _run(self, chart_type: str, x: str, y: str, title: str = "") -> str:
        S = state.STATE
        S.tools_used.append("create_chart")
        if not chartable(S.display_df):
            return ("CHART SKIPPED: a chart is not useful for an empty, single-row or non-numeric result. "
                    "Just give the final answer in words.")
        try:
            S.figure = build_figure(S.display_df, chart_type, x, y, title)
            S.figure_title = title
        except ValueError as e:
            S.log(f"create_chart error: {e}")
            return f"CHART ERROR: {e}"
        S.log(f"create_chart ok: {chart_type} x={x} y={y}")
        return f"Chart created ({chart_type}) with x={x}, y={y}."


create_chart = CreateChartTool()
