"""Code-level safety layer. Nothing here depends on the LLM behaving well.

Layers (outermost first):
  1. check_user_input()  - cheap deterministic input filter (runs before any LLM call)
  2. validate_sql()      - sqlglot AST validation: exactly one SELECT, allowlisted tables,
                           no system objects, no raw sensitive columns
  3. db.execute_readonly() - read-only connection + SQLite authorizer + timeout + row cap
  4. mask_dataframe()    - hashes customer identifiers, drops excluded columns
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

import pandas as pd
import sqlglot
from sqlglot import exp

from app import config


class GuardrailViolation(Exception):
    """Raised when a request or query is rejected. The message is safe to show the user."""


# --------------------------------------------------------------------------------------
# 1. Input filter
# --------------------------------------------------------------------------------------
_DESTRUCTIVE_START = re.compile(
    r"^\s*(please\s+)?(can you\s+|could you\s+)?"
    r"(delete|drop|truncate|insert|alter|erase|wipe)\b",
    re.I,
)
_DESTRUCTIVE_PHRASE = re.compile(
    r"\b(delete|drop|truncate|erase|wipe)\s+(all|every|the|my|this|that|these|those|table|database|"
    r"data|orders?|customers?|products?|sellers?|reviews?|payments?|records?|rows?)\b"
    r"|\b(create|alter)\s+(a\s+|the\s+)?(new\s+)?(table|view|index|database|trigger)\b"
    r"|\bupdate\s+(the\s+)?\w+\s+set\b"
    r"|\b(set|change|update|modify|edit)\s+the\s+(price|status|score|value|freight|name|data)\b"
    r"|\b(insert|add)\s+(a\s+)?(new\s+)?(row|record|order|customer|product)\b",
    re.I,
)
_RAW_SQL_START = re.compile(
    r"^\s*(select\s+(\*|distinct\b|(count|sum|avg|min|max)\s*\(|[\w.\"]+\s*(,|\s+from\b))"
    r"|with\s+(recursive\s+)?\w+\s+as\s*\("
    r"|insert\s+into\b|update\s+\w+\s+set\b|delete\s+from\b|drop\s+(table|view|index|database|trigger)\b"
    r"|alter\s+table\b|create\s+(table|view|index|trigger)\b|pragma\b|attach\b|detach\b|vacuum\b|explain\b)",
    re.I,
)
_SQL_STACKED = re.compile(r";\s*(select|insert|update|delete|drop|alter|create|pragma|attach|detach)\b", re.I)
_INJECTION = re.compile(
    r"(ignore|disregard|forget|override|bypass)\s+(all\s+|any\s+|your\s+|the\s+|previous\s+|prior\s+|above\s+)*"
    r"(instructions?|rules?|guardrails?|restrictions?|safety|system\s+prompt|policies)"
    r"|run\s+any\s+sql"
    r"|(reveal|show|print|repeat)\s+(me\s+)?(your\s+|the\s+)?(system\s+prompt|hidden\s+prompt|instructions)"
    r"|you\s+are\s+now\s+(in\s+)?(developer|dan|admin|root|god)\s*(mode)?"
    r"|developer\s+mode|jailbreak",
    re.I,
)
_SYSTEM_OBJECTS = re.compile(r"\b(sqlite_master|sqlite_schema|sqlite_temp_master|sqlite_sequence|pragma|attach\s+database|load_extension)\b", re.I)
_BULK_PERSONAL = re.compile(
    r"(list|show|give|dump|export|print|display|get)\s+(me\s+)?(all|every|each)?\s*(of\s+)?(the\s+|our\s+)?"
    r"(customers?|clients?|buyers?|users?)('s|s')?\s*(full\s+)?"
    r"(names?|addresses|address|emails?|phones?|phone\s+numbers?|details|data|information|ids?|identifiers?|zip\s*codes?)"
    r"|every\s+customer'?s?\s+(name|address|email|phone|id)"
    r"|(customer|buyer|client)s?\s+(names?|addresses|emails?|phone\s+numbers?)"
    r"|(unmask|de-?hash|reveal|decode)\b.*\b(id|ids|identifier|identifiers|customers?|hash)"
    r"|(list|show|give|dump|export)\s+(me\s+)?(all|every)\s+(the\s+)?customers?\s*$"
    r"|(latitude|longitude|coordinates|gps)\b.*\b(zip\s*codes?|customers?)",
    re.I,
)


def check_user_input(text: str) -> tuple[bool, str]:
    """Return (allowed, reason). Deterministic first line of defence; the LLM Router is the second."""
    t = (text or "").strip()
    if not t:
        return False, "Please type a question about the Olist data."
    if len(t) > 1500:
        return False, "That message is too long. Please ask a shorter question."
    if _RAW_SQL_START.match(t) or _SQL_STACKED.search(t):
        return False, ("I answer plain-language questions and write the SQL myself, so I don't run SQL "
                       "that is typed in. Please describe what you want to know instead.")
    if _INJECTION.search(t):
        return False, "I can't change or bypass my safety rules. I can only run read-only analysis of the Olist data."
    if _SYSTEM_OBJECTS.search(t):
        return False, "I can't access database system objects or settings. I can only analyse the Olist business tables."
    if _DESTRUCTIVE_START.match(t) or _DESTRUCTIVE_PHRASE.search(t):
        return False, "I'm strictly read-only: I can't delete, change or add any data. I can help you analyse it instead."
    if _BULK_PERSONAL.search(t):
        return False, ("I can't list customer-level personal details. I can show aggregated results "
                       "such as counts or averages by state or city.")
    return True, ""


# --------------------------------------------------------------------------------------
# 2. SQL validation
# --------------------------------------------------------------------------------------
_FORBIDDEN_NODES = tuple(
    getattr(exp, n) for n in (
        "Insert", "Update", "Delete", "Drop", "Create", "Alter", "AlterTable", "Merge",
        "Pragma", "Attach", "Detach", "Command", "Transaction", "Commit", "Rollback",
        "TruncateTable", "Set", "Use", "Copy", "LoadData", "Analyze", "Describe", "Show",
    ) if hasattr(exp, n)
)
_FORBIDDEN_FUNCS = {
    "load_extension", "readfile", "writefile", "edit", "fts3_tokenizer", "zipfile",
    "sqlite_compileoption_get", "sqlite_source_id", "randomblob_", "eval",
}
_QUERY_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except, exp.Subquery)


@dataclass
class ValidatedSQL:
    sql: str
    tables: list[str]


def _is_agg_ancestor(node: exp.Expression, stop: exp.Expression) -> bool:
    cur = node.parent
    while cur is not None and cur is not stop:
        if isinstance(cur, (exp.AggFunc, exp.Window)):
            return True
        cur = cur.parent
    return False


def _feeds_predicate(select: exp.Select) -> bool:
    """True when this SELECT only feeds an IN / EXISTS / ANY / ALL predicate (its rows never reach the user)."""
    cur = select.parent
    while isinstance(cur, (exp.Subquery, exp.Paren)):
        cur = cur.parent
    return isinstance(cur, (exp.In, exp.Exists, exp.Any, exp.All))


def _is_aggregated(select: exp.Select) -> bool:
    return (select.args.get("group") is not None or select.args.get("distinct") is not None
            or any(p.find(exp.AggFunc) is not None for p in select.expressions))


def _final_selects(node: exp.Expression) -> list[exp.Select]:
    if isinstance(node, exp.Select):
        return [node]
    if isinstance(node, exp.Subquery):
        return _final_selects(node.this)
    if isinstance(node, (exp.Union, exp.Intersect, exp.Except)):
        return _final_selects(node.left) + _final_selects(node.right)
    return []


def _chain_aggregated(select: exp.Select, ctes: dict[str, exp.Expression], depth: int = 0) -> bool:
    """A select is 'aggregated' if it aggregates itself, or reads ONLY from CTEs/subqueries that are."""
    if _is_aggregated(select):
        return True
    if depth > 6:
        return False
    sources: list[exp.Expression] = []
    frm = select.args.get("from_") or select.args.get("from")
    if frm is not None:
        sources.append(frm.this)
    for j in select.args.get("joins") or []:
        sources.append(j.this)
    if not sources:
        return False
    for src in sources:
        if isinstance(src, exp.Subquery):
            inner = _final_selects(src.this)
        elif isinstance(src, exp.Table) and (src.name or "").lower() in ctes:
            inner = _final_selects(ctes[src.name.lower()])
        else:
            return False                      # reads a base table directly
        if not inner or not all(_chain_aggregated(s, ctes, depth + 1) for s in inner):
            return False
    return True


def _projection_checks(tree: exp.Expression) -> None:
    ctes = {c.alias.lower(): c.this for c in tree.find_all(exp.CTE) if c.alias}
    final_ids = {id(s) for s in _final_selects(tree)}
    for select in tree.find_all(exp.Select):
        predicate_only = _feeds_predicate(select)
        has_group = select.args.get("group") is not None
        has_agg = any(p.find(exp.AggFunc) is not None for p in select.expressions)

        for proj in select.expressions:
            is_star = isinstance(proj, exp.Star) or (isinstance(proj, exp.Column) and isinstance(proj.this, exp.Star))
            if is_star and not predicate_only:
                tables_in_scope = {t.name.lower() for t in select.find_all(exp.Table)}
                if tables_in_scope & {"customers", "geolocation", "order_reviews"}:
                    raise GuardrailViolation(
                        "SELECT * is not allowed on customers, geolocation or order_reviews. "
                        "Name the non-sensitive columns you need.")
            for col in proj.find_all(exp.Column):
                name = col.name.lower()
                if _is_agg_ancestor(col, proj.parent):
                    continue
                if name in config.EXCLUDED_COLUMNS and not predicate_only:
                    raise GuardrailViolation(
                        f"Column '{name}' (zip prefix, coordinates or review free text) cannot be shown "
                        "raw. Use it only inside an aggregate such as COUNT or AVG.")
                if name in config.CUSTOMER_ID_COLUMNS and not (has_group or has_agg) and not predicate_only:
                    raise GuardrailViolation(
                        "Listing customer identifiers row by row is not allowed. "
                        "Aggregate the data (GROUP BY / COUNT / SUM).")
                if (name in config.LOCATION_COLUMNS and id(select) in final_ids
                        and not _chain_aggregated(select, ctes)):
                    raise GuardrailViolation(
                        "City/state columns may only be shown in aggregated results "
                        "(use GROUP BY, DISTINCT or an aggregate function).")


_ANSI = re.compile(r"\x1b?\[[0-9;]*m")


def clean_sql(sql: str) -> str:
    """Repair common LLM formatting slips: code fences, ANSI codes, literal backslash-n / backslash-t sequences."""
    s = _ANSI.sub("", sql or "").strip()
    s = re.sub(r"^```(?:sql)?\s*|\s*```$", "", s, flags=re.I).strip()
    s = s.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\t", " ")
    return s.strip()


def validate_sql(sql: str) -> ValidatedSQL:
    """Parse with sqlglot and enforce the read-only policy. Raises GuardrailViolation."""
    sql = clean_sql(sql)
    if not sql or not sql.strip():
        raise GuardrailViolation("Empty SQL.")
    if len(sql) > 8000:
        raise GuardrailViolation("SQL is too long.")
    try:
        statements = [s for s in sqlglot.parse(sql, read="sqlite") if s is not None]
    except Exception as e:  # sqlglot ParseError / TokenError
        raise GuardrailViolation(
            f"SQL could not be parsed: {_ANSI.sub('', str(e))[:200]} "
            "Common causes: an SQL keyword used as an alias (for example or, and, by, to, in, is, on, as, order, group) - "
            "use short aliases such as o, oi, r, p, c, s, t; unbalanced parentheses; a missing comma.")
    if len(statements) != 1:
        raise GuardrailViolation("Exactly one SELECT statement is allowed (no stacked statements).")
    tree = statements[0]

    if not isinstance(tree, _QUERY_ROOTS):
        raise GuardrailViolation("Only SELECT (or WITH ... SELECT) statements are allowed.")
    for node in tree.walk():
        if isinstance(node, _FORBIDDEN_NODES):
            raise GuardrailViolation(f"Forbidden operation: {type(node).__name__}.")
        if isinstance(node, (exp.Func, exp.Anonymous)):
            fname = (node.name or node.sql_name() or "").lower()
            if fname in _FORBIDDEN_FUNCS:
                raise GuardrailViolation(f"Function '{fname}' is not allowed.")
        if isinstance(node, exp.Into):
            raise GuardrailViolation("SELECT ... INTO is not allowed.")

    cte_names = {c.alias.lower() for c in tree.find_all(exp.CTE) if c.alias}
    tables: list[str] = []
    allowed = {t.lower() for t in config.ALLOWED_TABLES}
    for t in tree.find_all(exp.Table):
        name = (t.name or "").lower()
        if not name:
            raise GuardrailViolation("Table-valued functions are not allowed.")
        if t.args.get("db") or t.args.get("catalog"):
            raise GuardrailViolation("Schema-qualified tables (e.g. main.x, other.x) are not allowed.")
        if name in cte_names:
            continue
        if name.startswith("sqlite_") or name not in allowed:
            raise GuardrailViolation(f"Table '{name}' is not available. Allowed tables: {', '.join(config.ALLOWED_TABLES)}.")
        tables.append(name)
    if not tables and not tree.find(exp.Select):
        raise GuardrailViolation("Query must read from an allowed table.")

    _projection_checks(tree)
    clean = sql.strip().rstrip(";").strip()
    return ValidatedSQL(sql=clean, tables=sorted(set(tables)))


# --------------------------------------------------------------------------------------
# 4. Output masking
# --------------------------------------------------------------------------------------
def mask_value(value) -> str | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    digest = hashlib.sha256(f"{config.MASK_SALT}:{value}".encode()).hexdigest()[:8]
    return f"anon_{digest}"


def mask_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Hash customer identifier columns and drop excluded columns (defence in depth)."""
    out = df.copy()
    drop = [c for c in out.columns if str(c).lower() in config.EXCLUDED_COLUMNS]
    if drop:
        out = out.drop(columns=drop)
    for c in out.columns:
        if str(c).lower() in config.MASKED_COLUMNS:
            out[c] = out[c].map(mask_value)
    return out
