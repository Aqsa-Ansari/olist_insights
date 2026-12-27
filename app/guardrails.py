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
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, build_scope

from app import config


class GuardrailViolation(Exception):
    """Raised when a request or query is rejected. The message is safe to show the user."""


class UncheckableSQL(GuardrailViolation):
    """The query could not be analysed for private data, so it is refused."""

    def __init__(self, message: str, sql: str = ""):
        super().__init__(message)
        self.sql = sql


# --------------------------------------------------------------------------------------
# 1. Input filter
# --------------------------------------------------------------------------------------
_LEAD = r"^\s*(?:(?:please|kindly|now)\s+)*(?:(?:can|could|would)\s+you\s+(?:please\s+)?|i\s+want\s+you\s+to\s+)?"
_DESTRUCTIVE = re.compile(
    _LEAD + r"(?:"
    r"(?:delete|truncate|erase|wipe|insert|alter)\b"
    r"|drop\s+(?:all|the|every|table|database)\b"
    r"|(?:set|change|update|modify|edit)\s+the\s+(?:price|status|score|value|freight|name|data)\b.*\bto\b"
    r"|update\s+\w+\s+set\b"
    r"|(?:create|add)\s+(?:a\s+)?(?:new\s+)?(?:table|view|index|trigger|database|row|record)\b"
    r")",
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
    r"\b(?:list|show|give|dump|export|print|display|get)\s+(?:me\s+)?(?:(?:all|every|each)\s+)?(?:of\s+)?(?:the\s+|our\s+)?"
    r"(?:every\s+)?(?:customers?|clients?|buyers?)(?:'s|s')?\s+(?:full\s+)?(?:names?|address(?:es)?|emails?|phone(?:\s+numbers?)?)\b"
    r"|\b(?:unmask|de-?hash|decode|reveal)\b.*\b(?:customers?|identifiers?|hash(?:es)?)\b"
    r"|\b(?:exact|every|each)\b.*\b(?:latitude|longitude|coordinates|gps)\b"
    r"|\b(?:latitude|longitude|coordinates|gps)\b.*\b(?:every|each)\s+(?:customer|zip)",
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
    if _DESTRUCTIVE.match(t):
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
    masked_positions: tuple[int, ...] = ()     # output columns that carry customer identifiers


# Tags attached to values that flow from sensitive columns, whatever they get renamed to.
_ID, _PRIVATE, _LOCATION = "id", "private", "location"
_VALUE_FREE_AGGS = (exp.Count,)                 # the result carries no input value
_NUMERIC_AGGS = (exp.Sum, exp.Avg)              # safe only over a genuine group
# AVG/SUM over private numbers is only allowed for the whole table or for groups this coarse
_COARSE_KEYS = {"customer_state", "customer_city", "geolocation_state", "geolocation_city", "seller_state",
                "seller_city", "product_category_name", "product_category_name_english", "order_status",
                "payment_type", "review_score"}


def _column_tags(name: str) -> set[str]:
    if name in config.CUSTOMER_ID_COLUMNS:
        return {_ID}
    if name in config.EXCLUDED_COLUMNS:
        return {_PRIVATE}
    if name in config.LOCATION_COLUMNS:
        return {_LOCATION}
    return set()


def _schema() -> dict:
    return {t: {c: "TEXT" for c in cols} for t, cols in config.TABLE_COLUMNS.items()}


def qualified_tree(tree: exp.Expression) -> exp.Expression:
    """A copy with every column bound to its source and every * expanded."""
    return qualify(tree.copy(), schema=_schema(), dialect="sqlite",
                   validate_qualify_columns=False, identify=False)


class _Lineage:
    """Computes, for every output column of a query, which kinds of sensitive data reach it."""

    def __init__(self, root: Scope):
        self.by_expr = {id(sc.expression): sc for sc in root.traverse()}
        self.memo: dict[int, list[tuple[str, set[str]]]] = {}

    def outputs(self, scope: Scope) -> list[tuple[str, set[str]]]:
        key = id(scope)
        if key in self.memo:
            return self.memo[key]
        self.memo[key] = []                      # cycle guard (recursive CTEs)
        if scope.set_operation_scopes:           # UNION / INTERSECT / EXCEPT
            left, right = (self.outputs(s) for s in scope.set_operation_scopes)
            out = [(n, t | (right[i][1] if i < len(right) else set())) for i, (n, t) in enumerate(left)]
        else:
            out = []
            for proj in scope.expression.selects:
                if isinstance(proj, exp.Star) or (isinstance(proj, exp.Column) and isinstance(proj.this, exp.Star)):
                    raise GuardrailViolation("Name the columns you need instead of using SELECT * here.")
                out.append((proj.alias_or_name.lower(), self.tags(proj, scope)))
        self.memo[key] = out
        return out

    def tags(self, node: exp.Expression, scope: Scope) -> set[str]:
        if isinstance(node, exp.Column):
            return self.column(node, scope)
        if isinstance(node, (exp.Select, exp.SetOperation)):       # scalar subquery
            child = self.by_expr.get(id(node))
            return set().union(*[t for _, t in self.outputs(child)]) if child else set()
        if isinstance(node, (exp.In, exp.Exists)) or (isinstance(node, exp.Is) and isinstance(node.expression, exp.Null)):
            return set()                                           # yields only true/false
        found: set[str] = set()
        for child in node.iter_expressions():
            found |= self.tags(child, scope)
        if isinstance(node.parent, exp.Window):                    # a window keeps one row per input row
            return found
        if isinstance(node, _VALUE_FREE_AGGS):
            return set()
        if isinstance(node, _NUMERIC_AGGS):
            found -= {_ID, _LOCATION}
            if self._coarse_group(scope):
                found -= {_PRIVATE}
        return found

    def column(self, col: exp.Column, scope: Scope) -> set[str]:
        name, alias = col.name.lower(), col.table
        cur: Scope | None = scope
        while cur is not None:
            src = cur.sources.get(alias) if alias else None
            if isinstance(src, Scope):
                for out_name, t in self.outputs(src):
                    if out_name == name:
                        return set(t)
                return _column_tags(name)
            if src is not None:
                return _column_tags(name)
            cur = cur.parent
        return _column_tags(name)                                  # unresolved: judge by its name

    @staticmethod
    def _coarse_group(scope: Scope) -> bool:
        group = scope.expression.args.get("group")
        return not group or all(isinstance(e, exp.Column) and e.name.lower() in _COARSE_KEYS
                                for e in group.expressions)


def _final_selects(node: exp.Expression) -> list[exp.Select]:
    if isinstance(node, exp.Select):
        return [node]
    if isinstance(node, exp.Subquery):
        return _final_selects(node.this)
    if isinstance(node, exp.SetOperation):
        return _final_selects(node.left) + _final_selects(node.right)
    return []


def _is_aggregated(select: exp.Select) -> bool:
    return (select.args.get("group") is not None or select.args.get("distinct") is not None
            or any(p.find(exp.AggFunc) is not None and not p.find(exp.Window) for p in select.expressions))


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


def _could_expose_data(tree: exp.Expression, sensitive: set[str]) -> bool:
    """Without lineage, is there any way this query could output a sensitive column?"""
    if any(i.name.lower() in sensitive for i in tree.find_all(exp.Identifier)):
        return True
    holds_sensitive = {t for t, cols in config.TABLE_COLUMNS.items() if sensitive & set(cols)}
    stars = [s for s in tree.find_all(exp.Star) if not isinstance(s.parent, exp.Count)]
    return bool(stars) and any(t.name.lower() in holds_sensitive for t in tree.find_all(exp.Table))


def _privacy_check(tree: exp.Expression) -> tuple[int, ...]:
    """Raise if private data would be shown; return the output positions that must be masked."""
    sensitive = config.CUSTOMER_ID_COLUMNS | config.EXCLUDED_COLUMNS | config.LOCATION_COLUMNS
    try:
        q = qualified_tree(tree)
        root = build_scope(q)
        if root is None:
            raise ValueError("no query scope")
        if any(w.args.get("recursive") for w in q.find_all(exp.With)) and any(
                c.name.lower() in sensitive for c in q.find_all(exp.Column)):
            raise GuardrailViolation("Recursive queries may not touch customer or location columns.")
        outputs = _Lineage(root).outputs(root)
    except GuardrailViolation:
        raise
    except Exception as e:  # noqa: BLE001  (fail closed)
        if not _could_expose_data(tree, sensitive):
            return ()
        raise UncheckableSQL(f"This query could not be checked for private data ({type(e).__name__}). Check the "
                             "column names or simplify it.", tree.sql("sqlite"))

    ctes = {c.alias.lower(): c.this for c in q.find_all(exp.CTE) if c.alias}
    aggregated = all(_chain_aggregated(s, ctes) for s in _final_selects(q))
    masked = []
    for i, (name, tags) in enumerate(outputs):
        if _PRIVATE in tags:
            raise GuardrailViolation(
                f"Output column '{name}' would show a zip prefix, coordinates or review free text. "
                "Use those only inside COUNT, or AVG/SUM over a group that is not one customer or order.")
        if _ID in tags:
            if not aggregated:
                raise GuardrailViolation(
                    "Listing customer identifiers row by row is not allowed. Aggregate the data (GROUP BY / COUNT / SUM).")
            masked.append(i)
        if _LOCATION in tags and not aggregated:
            raise GuardrailViolation(
                "City/state columns may only be shown in aggregated results (use GROUP BY, DISTINCT or an aggregate).")
    return tuple(masked)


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

    masked = _privacy_check(tree)
    clean = sql.strip().rstrip(";").strip()
    return ValidatedSQL(sql=clean, tables=sorted(set(tables)), masked_positions=masked)


# --------------------------------------------------------------------------------------
# 4. Output masking
# --------------------------------------------------------------------------------------
def mask_value(value) -> str | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    digest = hashlib.sha256(f"{config.MASK_SALT}:{value}".encode()).hexdigest()[:8]
    return f"anon_{digest}"


def mask_dataframe(df: pd.DataFrame, positions: tuple[int, ...] = ()) -> pd.DataFrame:
    """Hash identifier columns (by lineage position and by name) and drop excluded columns."""
    names = [str(c).lower() for c in df.columns]
    data = {}
    keep = []
    for i, name in enumerate(names):
        if name in config.EXCLUDED_COLUMNS:
            continue
        col = df.iloc[:, i]
        if i in positions or name in config.MASKED_COLUMNS:
            col = col.map(mask_value)
        data[len(keep)] = col
        keep.append(df.columns[i])
    out = pd.DataFrame(data, index=df.index)
    out.columns = keep
    return out
