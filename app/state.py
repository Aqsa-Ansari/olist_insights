"""Structured state of the analytics Flow, plus the small per-run context shared with tools and guardrails.

`AnalyticsState` is the CrewAI Flow state. It is persisted per conversation (the chat id is the state id), so
follow-up questions read the previous turns from the Flow itself.  `RunContext` holds what must never be
persisted (callbacks, fault injection) and gives tools and guardrails access to the live state.
"""
from __future__ import annotations

import math
from typing import Any, Callable

import pandas as pd
from pydantic import BaseModel, Field


class Table(BaseModel):
    """A query or analysis result in a JSON-safe form (column order and duplicates preserved)."""
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)

    @classmethod
    def from_df(cls, df: pd.DataFrame) -> "Table":
        def plain(v):
            if hasattr(v, "item"):
                v = v.item()
            return None if isinstance(v, float) and math.isnan(v) else v
        return cls(columns=[str(c) for c in df.columns],
                   rows=[[plain(v) for v in row] for row in df.itertuples(index=False, name=None)])

    def to_df(self) -> pd.DataFrame:
        return pd.DataFrame(self.rows, columns=self.columns)


class Turn(BaseModel):
    role: str
    content: str
    sql: str = ""
    status: str = ""


class Plan(BaseModel):
    """What the Router agent decided."""
    decision: str = ""                 # proceed | clarify | answer | refuse
    reply: str = ""
    standalone_question: str = ""
    chart: str = "auto"                # auto | none | bar | line | pie | scatter
    analysis: str = "none"             # none | correlation | percentile | moving_average | growth_rate | pivot


class AnalyticsState(BaseModel):
    id: str = ""
    # ---- kept across turns of one conversation
    history: list[Turn] = Field(default_factory=list)
    # ---- reset at the start of every turn
    question: str = ""
    plan: Plan = Field(default_factory=Plan)
    status: str = ""                   # answered | clarify | refused | failed | error | direct
    answer: str = ""
    refused_by: str = ""
    sql: str = ""
    result: Table | None = None
    truncated: bool = False
    analysis_table: Table | None = None
    analysis_text: str = ""
    analysis_value: float | None = None
    analysis_ops: list[str] = Field(default_factory=list)
    figure_json: str = ""
    analyst_ok: bool = False
    analyst_notes: str = ""
    verdict: str = ""                  # "" | approve | reject
    validator_feedback: str = ""
    validator_verdict: str = ""
    validator_rejections: int = 0
    revisions: int = 0
    failures: int = 0                  # shared retry budget: SQL errors + guardrail failures + rejections
    sql_calls: int = 0
    fanout_warned: bool = False
    last_problem: str = ""
    fatal: str = ""                    # unrecoverable infrastructure problem
    queries: list[dict] = Field(default_factory=list)
    tools_used: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    trace: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    def reset_turn(self, question: str) -> None:
        fresh = AnalyticsState()
        for name in type(self).model_fields:
            if name not in ("id", "history"):
                setattr(self, name, getattr(fresh, name))
        self.question = question

    @property
    def display_table(self) -> Table | None:
        return self.analysis_table or self.result


class RunContext:
    def __init__(self, state_getter: Callable[[], AnalyticsState], inject: str = "",
                 on_step: Callable[[str], None] | None = None):
        self._get = state_getter
        self.inject = inject                    # "", "bad_column", "timeout", "db_down"
        self.injected_once = False
        self.on_step = on_step

    @property
    def state(self) -> AnalyticsState:
        return self._get()

    def log(self, text: str) -> None:
        self.state.trace.append(str(text).replace("\n", " ")[:400])

    def step(self, name: str) -> None:
        self.state.steps.append(name)
        if self.on_step:
            try:
                self.on_step(name)
            except Exception:  # noqa: BLE001  (a UI callback must never break a run)
                pass
