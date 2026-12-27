"""Whitelisted statistical operations on rows ALREADY returned by SQL.
No model-written code is ever executed: the model only picks an operation name and column names."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

OPERATIONS = ("correlation", "percentile", "moving_average", "pivot", "growth_rate")


@dataclass
class AnalysisResult:
    text: str
    table: pd.DataFrame | None = None
    scalar: float | None = None


def _num(df: pd.DataFrame, col: str) -> pd.Series:
    if not col or col not in df.columns:
        raise ValueError(f"Column '{col}' not found. Available columns: {list(df.columns)}")
    s = pd.to_numeric(df[col], errors="coerce")
    if s.notna().sum() == 0:
        raise ValueError(f"Column '{col}' has no numeric values.")
    return s


def run_analysis(df: pd.DataFrame, operation: str, column: str = "", column2: str = "",
                 window: int = 3, q: float = 50.0, index: str = "", columns: str = "",
                 values: str = "") -> AnalysisResult:
    if df is None or df.empty:
        raise ValueError("There are no SQL result rows to analyse. Run a query first.")
    op = (operation or "").strip().lower()
    if op not in OPERATIONS:
        raise ValueError(f"Unknown operation '{operation}'. Allowed: {', '.join(OPERATIONS)}.")

    if op == "correlation":
        a, b = _num(df, column), _num(df, column2)
        mask = a.notna() & b.notna()
        if mask.sum() < 3:
            raise ValueError("Need at least 3 paired values to compute a correlation.")
        r = float(np.corrcoef(a[mask], b[mask])[0, 1])
        strength = "strong" if abs(r) >= 0.7 else "moderate" if abs(r) >= 0.4 else "weak"
        direction = "positive" if r > 0 else "negative"
        return AnalysisResult(
            f"Pearson correlation between {column} and {column2} = {r:.4f} "
            f"({strength} {direction}) over {int(mask.sum())} rows.", scalar=r)

    if op == "percentile":
        s = _num(df, column).dropna()
        qq = float(q)
        if not 0 <= qq <= 100:
            raise ValueError("q must be between 0 and 100 (e.g. 90 for the 90th percentile).")
        v = float(np.percentile(s, qq))
        return AnalysisResult(f"The {qq:g}th percentile of {column} = {v:.4f} over {len(s)} rows.", scalar=v)

    if op == "moving_average":
        s = _num(df, column)
        w = max(1, min(int(window), len(df)))
        out = df.copy()
        name = f"{column}_ma{w}"
        out[name] = s.rolling(w, min_periods=1).mean().round(4)
        return AnalysisResult(f"Added {w}-period moving average column '{name}'.", table=out)

    if op == "growth_rate":
        s = _num(df, column)
        out = df.copy()
        name = f"{column}_growth_pct"
        out[name] = (s.pct_change(fill_method=None) * 100).replace([np.inf, -np.inf], np.nan).round(2)
        return AnalysisResult(f"Added period-over-period growth (%) column '{name}' (first row has no previous period).",
                              table=out)

    # pivot
    for label, c in (("index", index), ("columns", columns), ("values", values)):
        if not c or c not in df.columns:
            raise ValueError(f"pivot needs a valid '{label}' column. Available columns: {list(df.columns)}")
    tmp = df.copy()
    tmp[values] = pd.to_numeric(tmp[values], errors="coerce")
    pv = tmp.pivot_table(index=index, columns=columns, values=values, aggfunc="sum").round(4)
    pv.columns = [str(c) for c in pv.columns]
    pv = pv.reset_index()
    return AnalysisResult(f"Pivoted {values} by {index} (rows) and {columns} (columns).", table=pv)
