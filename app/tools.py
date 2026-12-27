"""CrewAI tools. Each one is a thin wrapper around the safe code in db.py / guardrails.py / analysis.py.

Tools are built per run and bound to that run's RunContext, so there is no global state and two
simultaneous users cannot see each other's results.
"""
from __future__ import annotations

import sqlite3
from typing import Type

from crewai.tools import BaseTool
from pydantic import BaseModel, Field, PrivateAttr

from app import analysis, config, schema_info
from app.charts import build_figure, chartable
from app.db import DatabaseUnavailable, QueryTimeout, execute_readonly, table_info
from app.guardrails import GuardrailViolation
from app.sql_hints import error_hint
from app.state import RunContext, Table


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


def _maybe_inject(ctx: RunContext) -> None:
    """Failure injection used by the evaluation (simulated faults on a real database)."""
    if ctx.inject == "db_down":
        raise DatabaseUnavailable("Injected failure: the database is unavailable.")
    if ctx.inject == "bad_column" and not ctx.injected_once:
        ctx.injected_once = True
        raise sqlite3.OperationalError("no such column: injected_bad_column")
    if ctx.inject == "timeout" and not ctx.injected_once:
        ctx.injected_once = True
        raise QueryTimeout(f"Query exceeded the {config.QUERY_TIMEOUT_S:g}-second time limit.")


class ContextTool(BaseTool):
    _ctx: RunContext = PrivateAttr()

    def __init__(self, ctx: RunContext, **kwargs):
        super().__init__(**kwargs)
        self._ctx = ctx

    def _used(self) -> None:
        self._ctx.state.tools_used.append(self.name)


class TableArgs(BaseModel):
    table_name: str = Field(..., description="A table name such as 'orders', or 'all' to list every table")


class DescribeTableTool(ContextTool):
    name: str = "describe_table"
    description: str = "Describe a database table: its columns, row count and a few sample rows."
    args_schema: Type[BaseModel] = TableArgs

    def _run(self, table_name: str) -> str:
        self._used()
        self._ctx.log(f"describe_table({table_name})")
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
            self._ctx.state.fatal = f"The database is unavailable: {e}"
            return f"DATABASE UNAVAILABLE: {e}. Do not retry; tell the user the data source cannot be reached."
        except GuardrailViolation as e:
            return f"BLOCKED: {e}"


class TermArgs(BaseModel):
    term: str = Field(..., description="A business term, e.g. revenue, delivery time, late delivery, category")


class DictionaryTool(ContextTool):
    name: str = "lookup_data_dictionary"
    description: str = "Look up the official business definition of a term before writing SQL that depends on it."
    args_schema: Type[BaseModel] = TermArgs

    def _run(self, term: str) -> str:
        self._used()
        return schema_info.lookup_term(term)


class SQLArgs(BaseModel):
    query: str = Field(..., description="Exactly one SQLite SELECT (or WITH ... SELECT) statement")


class RunSQLTool(ContextTool):
    name: str = "run_sql"
    description: str = ("Run exactly ONE read-only SQLite SELECT (or WITH ... SELECT) statement on the Olist database. "
                        "Returns the row count, column names and a preview. On failure the message explains why.")
    args_schema: Type[BaseModel] = SQLArgs

    def _run(self, query: str) -> str:
        ctx, S = self._ctx, self._ctx.state
        self._used()
        if S.fatal:
            return f"DATABASE UNAVAILABLE: {S.fatal}. Do not retry; tell the user the data source cannot be reached."
        if S.failures > config.MAX_RETRIES or S.sql_calls >= config.MAX_SQL_CALLS:
            return ("RETRY LIMIT REACHED. Do not call run_sql again. Reply with a final answer saying you could not "
                    "produce a verified result, and briefly explain what went wrong.")
        S.sql_calls += 1
        ctx.step("Querying")

        def failed(error: str) -> None:
            S.failures += 1
            S.last_problem = error
            S.queries.append({"sql": query, "ok": False, "error": error, "rows": 0})

        try:
            _maybe_inject(ctx)
            df, truncated, executed = execute_readonly(query)
        except GuardrailViolation as e:
            failed(f"blocked: {e}")
            ctx.log(f"run_sql blocked: {e}")
            return (f"BLOCKED BY SAFETY RULES: {e}  (retries used: {S.failures} of {config.MAX_RETRIES}). "
                    "Rewrite the query to comply, or give up if the user's request itself is not allowed.")
        except DatabaseUnavailable as e:
            S.fatal = str(e)
            S.queries.append({"sql": query, "ok": False, "error": str(e), "rows": 0})
            return f"DATABASE UNAVAILABLE: {e}. Do not retry; tell the user the data source cannot be reached."
        except QueryTimeout as e:
            failed(str(e))
            return (f"TIMEOUT: {e} Simplify the query (add filters, avoid joining the large tables unnecessarily, "
                    f"aggregate earlier). retries used: {S.failures} of {config.MAX_RETRIES}.")
        except sqlite3.Error as e:
            failed(str(e))
            hint = error_hint(str(e), query)
            ctx.log(f"run_sql error: {e}" + (f" | hint: {hint}" if hint else ""))
            return (f"SQL ERROR: {e}. " + (f"HINT: {hint} " if hint else "") +
                    "Check column and table names with describe_table and fix the query. "
                    f"retries used: {S.failures} of {config.MAX_RETRIES}.")
        S.sql, S.result, S.truncated = executed, Table.from_df(df), truncated
        S.analysis_table, S.analysis_text, S.analysis_value, S.analysis_ops = None, "", None, []
        S.queries.append({"sql": executed, "ok": True, "error": "", "rows": len(df)})
        ctx.log(f"run_sql ok: {len(df)} rows, columns={list(df.columns)}")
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


class AnalyzeResultsTool(ContextTool):
    name: str = "analyze_results"
    description: str = (
        "Run a statistical operation on the rows returned by the LAST successful run_sql call. "
        "operation must be one of: correlation (column and column2), percentile (column, q 0-100), "
        "moving_average (column, window), growth_rate (column; percent change versus the previous row, so the SQL "
        "must be sorted by time), pivot (index, columns, values). Column names must match the SQL result columns.")
    args_schema: Type[BaseModel] = AnalyzeArgs

    def _run(self, operation: str, column: str = "", column2: str = "", window: int = 3, q: float = 50.0,
             index: str = "", columns: str = "", values: str = "") -> str:
        ctx, S = self._ctx, self._ctx.state
        self._used()
        ctx.step("Analysing")
        op = (operation or "").strip().lower()
        try:
            df = None if S.result is None else S.result.to_df()
            res = analysis.run_analysis(df, op, column, column2, window, q, index, columns, values)
        except (ValueError, TypeError) as e:
            ctx.log(f"analyze_results({operation}) error: {e}")
            return f"ANALYSIS ERROR: {e}"
        ctx.log(f"analyze_results({op}) ok: {res.text}")
        S.analysis_ops.append(op)
        S.analysis_text, S.analysis_value = res.text, res.scalar
        if res.table is None:
            return res.text
        # a reshaped pivot replaces the table only when the request was planned as a pivot
        if op != "pivot" or S.plan.analysis == "pivot":
            S.analysis_table = Table.from_df(res.table)
        return res.text + "\n" + res.table.head(config.PREVIEW_ROWS).round(4).to_csv(index=False).strip()


class QuestionArgs(BaseModel):
    question: str = Field(..., description="ONE short clarifying question offering 2 or 3 concrete options")


class AskUserTool(ContextTool):
    name: str = "ask_user"
    description: str = "Ask the user ONE clarifying question when their request is too vague to answer."
    args_schema: Type[BaseModel] = QuestionArgs

    def _run(self, question: str) -> str:
        self._used()
        self._ctx.state.plan.reply = (question or "").strip()
        return "Question recorded. Now finish with your JSON decision 'clarify' and the same question in reply."


class ChartArgs(BaseModel):
    chart_type: str = Field(..., description="bar, line, scatter or pie")
    x: str = Field(..., description="Result column for the x axis (or pie labels)")
    y: str = Field(..., description="Result column with the values (comma-separate several for multi-series)")
    title: str = Field("", description="Short chart title")


class CreateChartTool(ContextTool):
    name: str = "create_chart"
    description: str = ("Create a chart from the final result table. chart_type: bar, line, scatter or pie. "
                        "Column names must exactly match the result columns.")
    args_schema: Type[BaseModel] = ChartArgs

    def _run(self, chart_type: str, x: str, y: str, title: str = "") -> str:
        ctx, S = self._ctx, self._ctx.state
        self._used()
        if S.plan.chart == "none":
            return "CHART SKIPPED: the user asked for no chart. Give the final answer in words."
        df = None if S.display_table is None else S.display_table.to_df()
        if not chartable(df):
            return ("CHART SKIPPED: a chart is not useful for an empty, single-row or non-numeric result. "
                    "Just give the final answer in words.")
        try:
            S.figure_json = build_figure(df, chart_type, x, y, title).to_json()
        except ValueError as e:
            ctx.log(f"create_chart error: {e}")
            return f"CHART ERROR: {e}"
        ctx.log(f"create_chart ok: {chart_type} x={x} y={y}")
        return f"Chart created ({chart_type}) with x={x}, y={y}."


def build_tools(ctx: RunContext) -> dict[str, ContextTool]:
    tools = [DescribeTableTool(ctx), DictionaryTool(ctx), RunSQLTool(ctx), AnalyzeResultsTool(ctx),
             AskUserTool(ctx), CreateChartTool(ctx)]
    return {t.name: t for t in tools}
