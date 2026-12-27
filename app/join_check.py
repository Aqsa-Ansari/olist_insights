"""Detect join fan-out: a SUM or COUNT inflated because a one-to-many table was joined in.

Schema knowledge only: order_items, order_payments and order_reviews can each hold several rows per order.
A source stops being 'many per order' once a subquery or CTE groups it by order_id.
"""
from __future__ import annotations

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import Scope, build_scope

from app.guardrails import clean_sql, qualified_tree

MANY_PER_ORDER = {"order_items", "order_payments", "order_reviews"}


def _fine_tables(source, depth: int = 0) -> set[str]:
    """The many-per-order tables whose row multiplicity this source still carries."""
    if isinstance(source, exp.Table):
        name = source.name.lower()
        return {name} if name in MANY_PER_ORDER else set()
    if not isinstance(source, Scope) or depth > 6 or not isinstance(source.expression, exp.Select):
        return set()
    node = source.expression
    if node.args.get("group") or node.args.get("distinct") or any(p.find(exp.AggFunc) for p in node.selects):
        return set()                                   # already aggregated
    found: set[str] = set()
    for _, src in source.selected_sources.values():
        found |= _fine_tables(src, depth + 1)
    return found


def fanout_problem(sql: str) -> str:
    try:
        root = build_scope(qualified_tree(sqlglot.parse_one(clean_sql(sql), read="sqlite")))
        for scope in root.traverse():
            node = scope.expression
            if not isinstance(node, exp.Select):
                continue
            fine = {alias: _fine_tables(src) for alias, (_, src) in scope.selected_sources.items()}
            fine = {a: t for a, t in fine.items() if t}
            if not fine or len(scope.selected_sources) < 2:
                continue
            aggs = [a for clause in list(node.selects) + [node.args.get("having"), node.args.get("order")] if clause
                    for a in clause.find_all(exp.Sum, exp.Count)]
            for agg in aggs:
                if isinstance(agg.this, exp.Distinct):
                    continue
                used = {c.table for c in agg.this.find_all(exp.Column) if c.table}
                if used:
                    others = [a for a in fine if a not in used]
                else:                                  # COUNT(*): needs two multiplying sources
                    others = list(fine) if len(fine) >= 2 else []
                if others:
                    tables = ", ".join(sorted(set().union(*(fine[a] for a in others))))
                    return (f"Possible double counting: {agg.sql('sqlite')} is computed after joining {tables}, "
                            "which has several rows per order.")
    except Exception:  # noqa: BLE001  (an advisory check must never break a run)
        return ""
    return ""
