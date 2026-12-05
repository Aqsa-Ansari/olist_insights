"""Per-question run state shared by tools and the flow.

A single module-level object is used on purpose: CrewAI may run tools in worker threads, so
thread-local / contextvar state would be lost. The app runs one question at a time.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

import pandas as pd


@dataclass
class RunState:
    question: str = ""
    failures: int = 0                 # shared retry counter: SQL errors + guardrail blocks + validator rejections
    sql_calls: int = 0
    tools_used: list[str] = field(default_factory=list)
    queries: list[dict] = field(default_factory=list)   # {sql, ok, error, rows}
    last_df: pd.DataFrame | None = None
    last_sql: str = ""
    last_truncated: bool = False
    analysis_df: pd.DataFrame | None = None
    analysis_text: str = ""
    analysis_ops: list[str] = field(default_factory=list)
    figure: Any = None
    figure_title: str = ""
    clarification: str = ""
    fatal: str = ""                   # unrecoverable infrastructure problem (e.g. database unavailable)
    inject: str = ""                  # failure injection: "", "bad_column", "timeout", "db_down"
    injected_once: bool = False
    steps: list[str] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)
    on_step: Callable[[str], None] | None = None

    def log(self, text: str) -> None:
        self.trace.append(str(text).replace("\n", " ")[:400])

    def step(self, name: str) -> None:
        self.steps.append(name)
        if self.on_step:
            try:
                self.on_step(name)
            except Exception:
                pass

    @property
    def display_df(self) -> pd.DataFrame | None:
        return self.analysis_df if self.analysis_df is not None else self.last_df


STATE = RunState()


def reset(question: str = "", inject: str = "", on_step: Callable[[str], None] | None = None) -> RunState:
    """Replace the global state with a fresh one (module attribute, so imports must use `state.STATE`)."""
    global STATE
    STATE = RunState(question=question, inject=inject, on_step=on_step)
    return STATE
