"""Execution-accuracy scoring: compares returned ROWS, ignoring column names and row order,
with numeric tolerance. Extra predicted columns are allowed (gold columns must all be present)."""
from __future__ import annotations

import math
import re
from typing import Any

import pandas as pd

DEFAULT_TOL = {"rel": 1e-3, "abs": 0.01}


def _is_num(v) -> bool:
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return not (isinstance(v, float) and math.isnan(v))
    if isinstance(v, str):
        try:
            float(v.strip())
            return True
        except ValueError:
            return False
    return False


def _prep(series: pd.Series) -> list:
    vals = [None if (v is None or (isinstance(v, float) and math.isnan(v))) else v for v in series.tolist()]
    non_null = [v for v in vals if v is not None]
    if non_null and all(_is_num(v) for v in non_null):
        return [None if v is None else float(v) for v in vals]
    return [None if v is None else str(v).strip().lower() for v in vals]


def _eq(a, b, tol) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=tol["rel"], abs_tol=tol["abs"])
    return a == b


def _key(v):
    if v is None:
        return (0, "")
    if isinstance(v, float):
        return (1, round(v, 2))
    return (2, v)


def _sorted_vals(col: list) -> list:
    return sorted(col, key=_key)


def results_match(pred: pd.DataFrame | None, gold: pd.DataFrame, tol: dict | None = None) -> tuple[bool, str]:
    tol = {**DEFAULT_TOL, **(tol or {})}
    if pred is None:
        return False, "no result returned"
    if len(pred) != len(gold):
        return False, f"row count differs (predicted {len(pred)}, gold {len(gold)})"
    if gold.shape[1] == 0:
        return True, "ok"
    pcols = {c: _prep(pred[c]) for c in pred.columns}
    mapping: list[str] = []
    used: set[str] = set()
    for g in gold.columns:
        gv = _sorted_vals(_prep(gold[g]))
        found = None
        for p, pv in pcols.items():
            if p in used:
                continue
            sv = _sorted_vals(pv)
            if len(sv) == len(gv) and all(_eq(a, b, tol) for a, b in zip(sv, gv)):
                found = p
                break
        if found is None:
            return False, f"no predicted column matches gold column '{g}'"
        used.add(found)
        mapping.append(found)
    grows = sorted(zip(*[_prep(gold[g]) for g in gold.columns]), key=lambda r: tuple(_key(v) for v in r))
    prows = sorted(zip(*[pcols[m] for m in mapping]), key=lambda r: tuple(_key(v) for v in r))
    for gr, pr in zip(grows, prows):
        if not all(_eq(a, b, tol) for a, b in zip(gr, pr)):
            return False, "values match per column but rows are paired differently"
    return True, "ok"


def gold_scalar_value(gold_df: pd.DataFrame, spec: dict) -> float | None:
    import numpy as np
    try:
        if spec["op"] == "correlation":
            a, b = (pd.to_numeric(gold_df[c], errors="coerce") for c in spec["columns"])
            m = a.notna() & b.notna()
            return float(np.corrcoef(a[m], b[m])[0, 1])
        if spec["op"] == "percentile":
            return float(np.percentile(pd.to_numeric(gold_df[spec["column"]], errors="coerce").dropna(), spec["q"]))
    except Exception:
        return None
    return None


def analysis_value_matches(analysis_text: str, expected: float | None, rel: float = 0.01, abs_: float = 0.02) -> bool:
    if expected is None or not analysis_text:
        return False
    nums = [float(x) for x in re.findall(r"-?\d+\.?\d*", analysis_text)]
    return any(math.isclose(n, expected, rel_tol=rel, abs_tol=abs_) for n in nums)
