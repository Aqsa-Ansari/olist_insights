"""Generic, schema-aware repair hints appended to SQL error messages (no question-specific logic)."""
from __future__ import annotations

import difflib
import re

import sqlglot
from sqlglot import exp

from app import config
from app.guardrails import clean_sql


def _alias_map(sql: str) -> dict[str, str]:
    try:
        tree = sqlglot.parse_one(clean_sql(sql), read="sqlite")
    except Exception:  # noqa: BLE001
        return {}
    m: dict[str, str] = {}
    for t in tree.find_all(exp.Table):
        if t.name:
            m[(t.alias or t.name).lower()] = t.name.lower()
    return m


def _join_hint(a: str | None, b: str) -> str:
    if not a or a == b or a not in config.TABLE_COLUMNS or b not in config.TABLE_COLUMNS:
        return ""
    common = [c for c in config.TABLE_COLUMNS[a] if c in config.TABLE_COLUMNS[b]]
    return f" Join {b} to {a} ON {a}.{common[0]} = {b}.{common[0]}." if common else ""


def error_hint(error: str, sql: str) -> str:
    """Return a short hint for 'no such column' / 'no such table' errors, or ''."""
    m = re.search(r"no such column:\s*(?:(\w+)\.)?(\w+)", error or "", re.I)
    if m:
        alias, col = m.group(1), m.group(2).lower()
        amap = _alias_map(sql)
        tbl = amap.get(alias.lower()) if alias else None
        parts = []
        if alias and tbl:
            cols = config.TABLE_COLUMNS.get(tbl)
            parts.append(f"In this query the alias '{alias}' refers to table '{tbl}'"
                         + (f", whose columns are: {', '.join(cols)}." if cols else "."))
        elif alias:
            parts.append(f"The alias '{alias}' is not defined in this query's FROM/JOIN clauses.")
        owners = [t for t, cols in config.TABLE_COLUMNS.items() if col in [c.lower() for c in cols]]
        if owners:
            parts.append(f"Column '{col}' exists in table(s): {', '.join(owners)}." +
                         "".join(_join_hint(tbl or next(iter(amap.values()), None), o) for o in owners[:1]))
        else:
            allcols = sorted({c for cols in config.TABLE_COLUMNS.values() for c in cols})
            close = difflib.get_close_matches(col, allcols, n=3, cutoff=0.6)
            parts.append(f"No column named '{col}' exists." + (f" Did you mean: {', '.join(close)}?" if close else ""))
        return " ".join(parts)
    m = re.search(r"no such table:\s*(\w+)", error or "", re.I)
    if m:
        close = difflib.get_close_matches(m.group(1).lower(), config.ALLOWED_TABLES, n=3, cutoff=0.5)
        return f"Available tables: {', '.join(config.ALLOWED_TABLES)}." + (f" Did you mean: {', '.join(close)}?" if close else "")
    return ""
