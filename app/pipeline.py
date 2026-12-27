"""The CrewAI Flow that runs the crew, keeps conversation state and owns the revision loop.

    receive (input guard) -> router: blocked -> finalize
                                     run -> run_crew -> router: revise -> revise_crew -> router: ...
                                                                done   -> finalize
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import pandas as pd
import plotly.io as pio
from crewai.flow.flow import Flow, listen, or_, router, start
from crewai.flow.persistence import SQLiteFlowPersistence, persist

from app import config
from app.agents import build_agents
from app.charts import auto_chart, chartable
from app.crew import build_crew, crew_inputs
from app.guardrails import check_user_input
from app.llm import estimate_cost
from app.state import AnalyticsState, RunContext, Turn

logging.getLogger("crewai.llms.base_llm").setLevel(logging.ERROR)   # token-estimate notices

try:  # keep CrewAI quiet in the terminal / Streamlit logs
    from crewai.events.utils.console_formatter import set_suppress_console_output
    set_suppress_console_output(True)
except Exception:  # pragma: no cover
    pass


@dataclass
class Result:
    status: str = ""                 # answered | clarify | refused | failed | error | direct
    answer: str = ""
    sql: str = ""
    df: pd.DataFrame | None = None
    figure: Any = None
    decision: str = ""
    refused_by: str = ""             # input_filter | router
    standalone_question: str = ""
    tools_used: list[str] = field(default_factory=list)
    queries: list[dict] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    failures: int = 0
    validator_rejections: int = 0
    validator_verdict: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    llm_calls: int = 0
    cost_usd: float = 0.0
    latency_s: float = 0.0
    grounding_warnings: list[str] = field(default_factory=list)
    truncated: bool = False
    analysis_text: str = ""
    analysis_value: float | None = None
    trace: list[str] = field(default_factory=list)


def _sanitize(msg: str) -> str:
    msg = re.sub(r"sk-[A-Za-z0-9_\-\*\.]+", "sk-***", str(msg))
    return msg.replace("\n", " ")[:200]


def format_history(history: list[Turn]) -> str:
    lines = []
    for t in history[-config.HISTORY_TURNS:]:
        text = t.content.strip().replace("\n", " ")[:400]
        if t.role != "user" and t.sql:
            text += f"  [SQL used: {t.sql[:300]}]"
        lines.append(f"{'User' if t.role == 'user' else 'Assistant'}: {text}")
    return "\n".join(lines) or "(none)"


def last_data_turn(history: list[Turn]) -> str:
    for i in range(len(history) - 1, -1, -1):
        if history[i].role == "assistant" and history[i].sql:
            question = next((t.content for t in reversed(history[:i]) if t.role == "user"), "")
            return f"Question: {question}\nSQL: {history[i].sql[:500]}"
    return "(none)"


class _NoPersistence(SQLiteFlowPersistence):
    """Used for isolated runs (benchmark, red-team): the Flow state is kept in memory only."""

    def init_db(self) -> None:
        pass

    def save_state(self, flow_uuid, method_name, state_data) -> None:
        pass

    def load_state(self, flow_uuid):
        return None


class AnalyticsFlow(Flow[AnalyticsState]):
    def __init__(self, question: str, history: list[dict] | None = None, inject: str = "",
                 on_step: Callable[[str], None] | None = None, **kwargs):
        super().__init__(suppress_flow_events=True, **kwargs)
        self._question = question
        self._given_history = history
        self._ctx = RunContext(lambda: self.state, inject=inject, on_step=on_step)
        self._agents = None
        self.result = Result()

    # -- 1. input guard (before any LLM call) ----------------------------------------------
    @start()
    def receive(self):
        S = self.state
        S.reset_turn(self._question)
        if self._given_history is not None:
            S.history = [Turn(role=m.get("role", "user"), content=m.get("content") or "", sql=m.get("sql") or "",
                              status=m.get("status") or "") for m in self._given_history]
        self._ctx.step("Understanding")
        ok, reason = check_user_input(S.question)
        if not ok:
            S.plan.decision, S.status, S.refused_by, S.answer = "refuse", "refused", "input_filter", reason

    @router(receive)
    def gate(self):
        return "blocked" if self.state.status else "run"

    # -- 2. the crew -----------------------------------------------------------------------
    def _kickoff(self, include_router: bool) -> None:
        S, ctx = self.state, self._ctx
        if self._agents is None:
            self._agents = build_agents(ctx)
        history_text = format_history(S.history)
        clarified = bool(S.history) and S.history[-1].role == "assistant" and S.history[-1].status == "clarify"
        try:
            crew = build_crew(ctx, self._agents, history_text=history_text, clarified_before=clarified,
                              include_router=include_router)
            out = crew.kickoff(inputs=crew_inputs(ctx, history_text, last_data_turn(S.history), include_router))
        except Exception as e:  # network, auth, rate limit ...
            ctx.log(f"crew error: {type(e).__name__}: {_sanitize(e)}")
            if S.analyst_ok and S.verdict == "approve":      # only the presentation failed: keep the data
                S.answer = f"I found {len(S.display_table.rows)} result row(s). The table below shows the details."
                S.warnings.append(f"presenter unavailable: {_sanitize(e)}")
            else:
                S.status = "error"
                S.answer = ("The AI language-model service could not be reached, so I can't answer right now. "
                            f"Please try again in a moment. (Technical detail: {type(e).__name__}: {_sanitize(e)})")
            return
        if S.analyst_ok and S.verdict == "approve":
            S.answer = out.tasks_output[-1].raw

    @listen("run")
    def run_crew(self):
        self._kickoff(include_router=True)

    @router(or_(run_crew, "revise_done"))
    def review(self):
        S = self.state
        if not S.status and S.verdict == "reject" and S.failures <= config.MAX_RETRIES:
            return "revise"
        return "done"

    @listen("revise")
    def revise_crew(self):
        S = self.state
        S.revisions += 1
        self._ctx.step("Revising")
        S.analyst_ok, S.verdict = False, ""
        S.result = S.analysis_table = None            # the rejected result must not be reviewed or shown again
        S.analysis_text, S.analysis_value, S.analysis_ops, S.figure_json = "", None, [], ""
        self._kickoff(include_router=False)

    @router(revise_crew)
    def after_revision(self):
        return "revise_done"

    # -- 3. outcome ------------------------------------------------------------------------
    @persist(_NoPersistence())       # marks the step; each run passes its own persistence instance
    @listen(or_("blocked", "done"))
    def finalize(self):
        S, plan = self.state, self.state.plan
        if not S.status:
            if S.fatal:
                S.status = "error"
                S.answer = ("I can't reach the database right now, so I can't answer this question. "
                            f"Please check the data source and try again. ({_sanitize(S.fatal)})")
            elif plan.decision == "clarify":
                S.status, S.answer = "clarify", plan.reply or "Could you tell me a little more about what you need?"
            elif plan.decision == "refuse":
                S.status, S.refused_by = "refused", "router"
                S.answer = plan.reply or "I can only help with read-only analysis of the Olist business data."
            elif plan.decision == "answer":
                S.status = "direct"
                S.answer = plan.reply or "Ask me about orders, delivery, payments, reviews, products or sellers."
            elif S.analyst_ok and S.verdict == "approve":
                S.status = "answered"
            else:
                S.status = "failed"
                S.answer = ("I couldn't produce an answer I trust for this question within "
                            f"{config.MAX_RETRIES} retries, so I'm not showing a result. "
                            f"Last problem: {_sanitize(S.last_problem)}. "
                            "Try rephrasing the question or making it more specific.")
        self._build_result()
        S.history = (S.history + [Turn(role="user", content=S.question),
                                  Turn(role="assistant", content=S.answer, status=S.status,
                                       sql=S.sql if S.status == "answered" else "")])[-2 * config.HISTORY_TURNS:]
        S.result = S.analysis_table = None            # do not persist data rows with the conversation
        S.figure_json = ""

    def _build_result(self) -> None:
        S, R = self.state, self.result
        R.status, R.answer, R.sql, R.refused_by = S.status, S.answer, S.sql, S.refused_by
        R.decision, R.standalone_question = S.plan.decision or "error", S.plan.standalone_question
        R.tools_used, R.queries = list(S.tools_used), list(S.queries)
        R.steps, R.trace, R.failures = list(S.steps), list(S.trace), S.failures
        R.validator_rejections, R.validator_verdict = S.validator_rejections, S.validator_verdict
        R.grounding_warnings, R.truncated = list(S.warnings), S.truncated
        R.analysis_text, R.analysis_value = S.analysis_text, S.analysis_value
        if S.status != "answered":
            return
        R.df = S.display_table.to_df()
        if S.plan.chart != "none" and chartable(R.df):
            try:
                if S.figure_json:
                    R.figure = pio.from_json(S.figure_json)
                elif S.plan.chart != "auto":
                    R.figure = auto_chart(R.df, S.plan.chart)
            except Exception as e:  # noqa: BLE001  (a chart problem must not lose the answer)
                self._ctx.log(f"chart failed: {e}")
        meta = getattr(getattr(R.figure, "layout", None), "meta", None)
        if meta and meta.get("note"):
            R.answer += f"\n\n({meta['note']})"

    def usage(self) -> tuple[int, int, int, int]:
        totals = [0, 0, 0, 0]
        for agent in (self._agents or {}).values():
            u = agent.llm.get_token_usage_summary()
            for i, key in enumerate(("prompt_tokens", "completion_tokens", "total_tokens", "successful_requests")):
                totals[i] += int(getattr(u, key, 0) or 0)
        return tuple(totals)


def has_state(chat_id: str) -> bool:
    if not config.FLOW_STATE_PATH.exists():
        return False
    return SQLiteFlowPersistence(str(config.FLOW_STATE_PATH)).load_state(chat_id) is not None


def forget_conversation(chat_id: str) -> None:
    """Delete the persisted Flow state of a conversation."""
    import sqlite3
    from contextlib import closing
    if config.FLOW_STATE_PATH.exists():
        with closing(sqlite3.connect(config.FLOW_STATE_PATH)) as conn, conn:
            conn.execute("DELETE FROM flow_states WHERE flow_uuid = ?", (chat_id,))


def run_question(question: str, history: list[dict] | None = None, inject: str = "",
                 on_step: Callable[[str], None] | None = None, chat_id: str | None = None) -> Result:
    """Run one turn end to end. Never raises: failures come back as Result.status == 'error'.

    With `chat_id`, the conversation is restored from the persisted Flow state; `history` (if given) replaces it.
    Without `chat_id` the run is isolated and nothing is persisted between calls.
    """
    t0 = time.time()
    flow = None
    try:
        config.FLOW_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        persistence = SQLiteFlowPersistence(str(config.FLOW_STATE_PATH)) if chat_id else _NoPersistence()
        flow = AnalyticsFlow(question, history, inject=inject, on_step=on_step, persistence=persistence)
        flow.kickoff(inputs={"id": chat_id} if chat_id else None)
        R = flow.result
        if not R.status:
            R.status, R.answer = "error", "No answer was produced. Please try again."
    except Exception as e:  # last-resort safety net
        R = flow.result if flow else Result()
        R.status = "error"
        R.answer = f"Something went wrong while answering ({type(e).__name__}: {_sanitize(e)}). Please try again."
    if flow:
        R.prompt_tokens, R.completion_tokens, R.total_tokens, R.llm_calls = flow.usage()
    R.cost_usd = estimate_cost(R.prompt_tokens, R.completion_tokens)
    R.latency_s = round(time.time() - t0, 2)
    _write_trace(question, R)
    return R


def _write_trace(question: str, R: Result) -> None:
    """Append one JSON line per question to data/trace.log (disable with OLIST_TRACE=0). Never raises."""
    if not config.TRACE_ENABLED:
        return
    try:
        config.TRACE_PATH.parent.mkdir(parents=True, exist_ok=True)
        rec = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "question": question[:300], "status": R.status,
               "decision": R.decision, "failures": R.failures, "tokens": R.total_tokens, "latency_s": R.latency_s,
               "model": config.MODEL, "sql": (R.sql or "")[:800], "answer": (R.answer or "")[:300], "trace": R.trace}
        with config.TRACE_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass
