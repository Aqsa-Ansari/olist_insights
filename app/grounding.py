"""Check that the numbers written in an answer can be traced to the tool output."""
from __future__ import annotations

import re

import pandas as pd

_NUM = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?(?:\s?(?:%|(?:thousand|million|billion|bn|k|m)\b))?", re.I)
_DATE = re.compile(r"\b(?:19|20)\d{2}-\d{2}(?:-\d{2})?\b")
_MULT = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "bn": 1e9, "billion": 1e9}


def _parse(token: str) -> tuple[float, str] | None:
    m = re.match(r"(-?\d[\d,]*(?:\.\d+)?)\s?(.*)", token.strip())
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "")), m.group(2).lower()
    except ValueError:
        return None


def ungrounded_numbers(answer: str, df: pd.DataFrame | None, extra_text: str = "") -> list[str]:
    """Numbers in the answer that match no value in the result, the analysis, or `extra_text`.

    Small integers (0-10) and years are ignored: they are almost always ranks, list sizes or dates."""
    known: set[float] = set()
    if df is not None:
        known.add(float(len(df)))
        for i in range(df.shape[1]):
            known.update(float(v) for v in pd.to_numeric(df.iloc[:, i], errors="coerce").dropna())
    for token in _NUM.findall(_DATE.sub(" ", extra_text or "")):
        parsed = _parse(token)
        if parsed:
            known.add(parsed[0] * _MULT.get(parsed[1], 1))
    bad = []
    for m in _NUM.finditer(_DATE.sub(" ", answer or "")):
        parsed = _parse(m.group())
        if not parsed:
            continue
        value, suffix = parsed
        value *= _MULT.get(suffix, 1)
        if value.is_integer() and (abs(value) <= 10 or 1990 <= value <= 2100):
            continue
        candidates = [value, value / 100] if suffix == "%" else [value]
        # a negative change is often written as "fell by 26%": compare magnitudes as well
        if not any(abs(abs(k) - abs(c)) <= max(0.011 * abs(k), 0.06) for c in candidates for k in known):
            bad.append(m.group().strip())
    return bad
