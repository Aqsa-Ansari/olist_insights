"""Plotly charts in the app's soft pastel style."""
from __future__ import annotations

import re

import pandas as pd
import plotly.graph_objects as go

PASTEL = ["#6FA8C9", "#8CBFA6", "#E3A99C", "#B5A7D9", "#EBCB8B", "#7DC4C4", "#D9A3B8", "#A9BCD0"]
INK = "#263544"
GRID = "#DCE6EE"
CHART_TYPES = ("bar", "line", "scatter", "pie")
MAX_BARS = 25        # more categories than this is unreadable: chart the top TOP_BARS instead
TOP_BARS = 15
MAX_PIE = 6


def numeric_columns(df: pd.DataFrame) -> list[str]:
    return [c for c in df.columns if pd.to_numeric(df[c], errors="coerce").notna().sum() > 0
            and (str(df[c].dtype) != "object" or pd.to_numeric(df[c], errors="coerce").notna().all())]


def chartable(df: pd.DataFrame | None) -> bool:
    """Code rule: no chart for empty, single-row or all-text results."""
    return df is not None and len(df) >= 2 and df.shape[1] >= 2 and len(numeric_columns(df)) >= 1


def auto_chart(df: pd.DataFrame, chart_type: str, title: str = ""):
    """Fallback used only when the user explicitly asked for a chart type and the model did not create one."""
    nums = numeric_columns(df)
    x = df.columns[0]
    ys = [c for c in nums if c != x]
    if not ys:
        return None
    return build_figure(df, chart_type, x, ys[0], title)


def _is_time_axis(s: pd.Series) -> bool:
    return bool(len(s)) and all(re.fullmatch(r"(19|20)\d{2}([-/ ]?(Q?\d{1,2}))?([-/]\d{1,2})?( .*)?", str(v)) for v in s.dropna())


def build_figure(df: pd.DataFrame, chart_type: str, x: str, y: str, title: str = "") -> go.Figure:
    ct = (chart_type or "").lower().strip()
    if ct not in CHART_TYPES:
        raise ValueError(f"chart_type must be one of {CHART_TYPES}")
    if df is None or df.empty:
        raise ValueError("There is no data to chart.")
    if x not in df.columns:
        raise ValueError(f"x column '{x}' not found. Available columns: {list(df.columns)}")
    ys = [c.strip() for c in str(y).split(",") if c.strip()]
    if not ys:
        raise ValueError("Provide at least one y column.")
    for c in ys:
        if c not in df.columns:
            raise ValueError(f"y column '{c}' not found. Available columns: {list(df.columns)}")
    data = df.copy()
    for c in ys:
        data[c] = pd.to_numeric(data[c], errors="coerce")
    notes = []
    if ct == "pie" and len(data) > MAX_PIE:
        ct = "bar"
        notes.append(f"Shown as a bar chart because a pie chart is hard to read with more than {MAX_PIE} slices.")
    if ct == "bar" and len(data) > MAX_BARS and not _is_time_axis(data[x]):
        values = data[ys[0]].dropna()
        if values.is_monotonic_increasing or values.is_monotonic_decreasing:
            notes.append(f"The chart shows the first {TOP_BARS} of {len(data)} rows, in the order of the table.")
        else:
            notes.append(f"The chart shows the {TOP_BARS} largest of {len(data)} rows.")
            data = data.sort_values(ys[0], ascending=False)
        data = data.head(TOP_BARS)
    if len(data) > 200:
        notes.append(f"The chart shows the first 200 of {len(data)} rows.")
        data = data.head(200)

    fig = go.Figure()
    if ct == "pie":
        d = data.head(12)
        fig.add_trace(go.Pie(labels=d[x].astype(str), values=d[ys[0]], hole=0.45,
                             marker=dict(colors=PASTEL, line=dict(color="white", width=2)),
                             textinfo="label+percent"))
    else:
        for i, c in enumerate(ys):
            color = PASTEL[i % len(PASTEL)]
            if ct == "bar":
                fig.add_trace(go.Bar(x=data[x].astype(str), y=data[c], name=c,
                                     marker=dict(color=color, cornerradius=6)))
            elif ct == "line":
                fig.add_trace(go.Scatter(x=data[x].astype(str), y=data[c], name=c, mode="lines+markers",
                                         line=dict(color=color, width=3), marker=dict(size=7)))
            else:
                xs = pd.to_numeric(data[x], errors="coerce")
                fig.add_trace(go.Scatter(x=xs if xs.notna().any() else data[x].astype(str), y=data[c], name=c,
                                         mode="markers", marker=dict(color=color, size=10, opacity=0.8)))
    fig.update_layout(
        title=dict(text=title or "", font=dict(size=16, color=INK)),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Plus Jakarta Sans, Segoe UI, Arial, sans-serif", color=INK, size=13),
        margin=dict(l=10, r=10, t=50 if title else 20, b=10),
        legend=dict(orientation="h", y=-0.2), height=380, colorway=PASTEL,
        barmode="group",
    )
    fig.update_layout(meta={"note": " ".join(notes)})
    if ct != "pie":
        fig.update_xaxes(showgrid=False, linecolor=GRID, title=x)
        fig.update_yaxes(gridcolor=GRID, zeroline=False, title=ys[0] if len(ys) == 1 else "")
    return fig
