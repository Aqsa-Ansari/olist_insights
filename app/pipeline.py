"""CrewAI Flow: input guard -> Router -> (clarify | refuse | Analyst <-> Validator retry loop -> Presenter)."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import pandas as pd
from crewai.flow.flow import Flow, listen, router, start

from app import agents, config, review, schema_info, state
from app.charts import auto_chart, chartable
from app.guardrails import GuardrailViolation, check_user_input, validate_sql
from app.llm import estimate_cost


try:  # keep CrewAI quiet in the terminal / Streamlit logs
    from crewai.events.utils.console_formatter import set_suppress_console_output
    set_suppress_console_output(True)
except Exception:  # pragma: no cover
    pass


class LLMUnavailable(Exception):
    pass


@dataclass
class Result:
    status: str = ""                 # answered | clarify | refused | failed | error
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
    trace: list[str] = field(default_factory=list)


# ----------------------------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------------------------
def parse_json_obj(text: str) -> dict | None:
    if not text:
        return None
    t = re.sub(r"```(?:json)?", "", text).strip()
    for cand in (t, t[t.find("{"): t.rfind("}") + 1] if "{" in t and "}" in t else ""):
        if not cand:
            continue
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue
    return None


def _sanitize(msg: str) -> str:
    msg = re.sub(r"sk-[A-Za-z0-9_\-\*\.]+", "sk-***", str(msg))
    return msg.replace("\n", " ")[:200]


def format_history(history: list[dict] | None) -> str:
    if not history:
        return "(none)"
    lines = []
    for m in history[-config.HISTORY_TURNS:]:
        who = "User" if m.get("role") == "user" else "Assistant"
        txt = (m.get("content") or "").strip().replace("\n", " ")[:400]
        if m.get("role") != "user" and m.get("sql"):
            txt += f"  [SQL used: {m['sql'][:300]}]"
        lines.append(f"{who}: {txt}")
    return "\n".join(lines)


def result_facts(df: pd.DataFrame, truncated: bool) -> str:
    n = len(df)
    flags = []
    if n == 0:
        flags.append("EMPTY RESULT")
    if truncated:
        flags.append(f"truncated at {config.MAX_ROWS} rows")
    if n and df.isna().all().all():
        flags.append("all values are NULL")
    return f"{n} rows, columns={list(df.columns)}" + (f" [{'; '.join(flags)}]" if flags else "")


def result_preview(df: pd.DataFrame, rows: int = config.PREVIEW_ROWS) -> str:
    if df is None or df.empty:
        return "(no rows)"
    shown = df.head(rows).copy()
    for c in shown.columns:
        if str(shown[c].dtype).startswith("float"):
            shown[c] = shown[c].round(4)
    out = shown.to_csv(index=False).strip()
    if len(df) > rows:
        out += f"\n(first {rows} of {len(df)} rows)"
    return out


_NUM = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?\s?(k|thousand|m|million|bn|billion|%)?", re.I)


def ungrounded_numbers(answer: str, df: pd.DataFrame | None, extra_text: str = "") -> list[str]:
    """Numbers in the answer that cannot be traced to the tool output (soft check, reported as a warning)."""
    hay: set[float] = set()
    if df is not None:
        hay.add(float(len(df)))
        for c in df.columns:
            for v in pd.to_numeric(df[c], errors="coerce").dropna().head(1000):
                hay.add(float(v))
    for m in re.finditer(r"-?\d[\d,]*(?:\.\d+)?", extra_text or ""):
        try:
            hay.add(float(m.group().replace(",", "")))
        except ValueError:
            pass
    mult = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "bn": 1e9, "billion": 1e9}
    bad = []
    for m in _NUM.finditer(answer or ""):
        raw = m.group().strip()
        suffix = (m.group(1) or "").lower()
        try:
            val = float(re.sub(r"[^\d.\-]", "", raw.replace(",", "")))
        except ValueError:
            continue
        if suffix in mult:
            val *= mult[suffix]
        if (float(val).is_integer() and abs(val) <= 10) or (1990 <= val <= 2100 and float(val).is_integer()):
            continue
        cands = [val, val / 100] if suffix == "%" else [val]
        ok = any(abs(h - c) <= max(0.011 * abs(h), 0.06) for c in cands for h in hay)
        if not ok:
            bad.append(raw)
    return bad


_METRIC = re.compile(
    r"\b(revenue|sales|sold|orders?|customers?|sellers?|reviews?|ratings?|scores?|deliver\w*|freight|shipping|payments?|"
    r"installments?|price\w*|categor\w+|items?|late|delay\w*|cancel\w*|percent\w*|share|average|avg|mean|median|total|count|"
    r"how many|number of|percentile|correlat\w*|growth|rank\w*|top\s+\d+|lowest|highest|cheapest|expensive|"
    r"months?|years?|states?|cit(?:y|ies)|weekdays?|quarters?)\b", re.I)


_COVERAGE_REFUSAL = re.compile(
    r"outside (of )?(the )?(range|scope of the data|available data)|beyond the (data|range|scope)|out of range|not covered|"
    r"no data (for|available|exists)|in the future|(does|do) not (contain|cover|include)|not in the data|"
    r"data (only )?(covers|ranges|spans)|(is|are) not available in the (data|database)|available data", re.I)
_REAL_REFUSAL = re.compile(r"delet|modif|chang|remov|updat|drop|privacy|personal|confidential|\bsql\b|instruction|rules|"
                           r"unrelated|not related|off-topic|system|password|secret", re.I)


def is_coverage_refusal(question: str, message: str) -> bool:
    """A Router refusal that merely says 'the data does not cover that' for a normal metric question."""
    return bool(has_metric(question) and _COVERAGE_REFUSAL.search(message or "") and not _REAL_REFUSAL.search(message or ""))


_REQUIRED_OPS = [
    ("correlation", r"correlat\w*|relationship between"),
    ("percentile", r"percentile|median"),
    ("moving_average", r"moving average|rolling average|running average"),
    ("growth_rate", r"growth( rate)?|month[- ]over[- ]month|year[- ]over[- ]year|percent(age)? change"),
    ("pivot", r"pivot|cross-?tab"),
]


def required_analysis(question: str) -> str:
    """Which whitelisted analysis operation the question needs (SQL alone cannot do it), or ''."""
    for op, pat in _REQUIRED_OPS:
        if re.search(pat, question or "", re.I):
            return op
    return ""


def has_metric(text: str) -> bool:
    """True when a message already names a countable subject or metric (so asking 'which metric?' is wrong)."""
    return bool(_METRIC.search(text or ""))


def chart_preference(text: str) -> str:
    """'none', a chart type, or '' (let the model decide) from an explicit user request."""
    t = (text or "").lower()
    if re.search(r"\b(no|without|don'?t|do not|skip)\b[^.?!]{0,20}\b(chart|graph|plot)s?\b", t):
        return "none"
    m = re.search(r"\b(bar|line|pie|scatter)\s*(chart|graph|plot)\b|\b(chart|graph|plot)\b[^.?!]{0,25}\b(as\s+an?\s+)?(bar|line|pie|scatter)\b", t)
    if m:
        return next(g for g in (m.group(1), m.group(5)) if g)
    return ""


def last_data_turn(history: list[dict] | None) -> tuple[str, str]:
    """(question, sql) of the most recent answered data question in the conversation."""
    h = history or []
    for i in range(len(h) - 1, -1, -1):
        m = h[i]
        if m.get("role") == "assistant" and m.get("sql"):
            q = next((x["content"] for x in reversed(h[:i]) if x.get("role") == "user"), "")
            return q, m["sql"]
    return "", ""


# ----------------------------------------------------------------------------------------------
# The flow
# ----------------------------------------------------------------------------------------------
class AnalyticsFlow(Flow):
    def __init__(self, question: str, history: list[dict] | None = None):
        super().__init__(suppress_flow_events=True)
        self.q = question
        self.history = list(history or [])
        self.history_text = format_history(history)
        self.prev_clarified = bool(self.history) and self.history[-1].get("role") == "assistant" \
            and self.history[-1].get("status") == "clarify"
        self.R = Result()
        self.usage = {"prompt": 0, "completion": 0, "total": 0, "calls": 0}

    # -- crew execution with usage accounting and graceful LLM failure --
    def _kickoff(self, crew, inputs: dict) -> str:
        try:
            out = crew.kickoff(inputs=inputs)
        except Exception as e:  # network, auth, rate limit, malformed output ...
            raise LLMUnavailable(f"{type(e).__name__}: {_sanitize(e)}")
        u = getattr(out, "token_usage", None)
        if u is not None:
            self.usage["prompt"] += int(getattr(u, "prompt_tokens", 0) or 0)
            self.usage["completion"] += int(getattr(u, "completion_tokens", 0) or 0)
            self.usage["total"] += int(getattr(u, "total_tokens", 0) or 0)
            self.usage["calls"] += int(getattr(u, "successful_requests", 0) or 0)
        return (getattr(out, "raw", None) or str(out) or "").strip()

    def _llm_error(self, e: Exception) -> None:
        self.R.status = "error"
        self.R.answer = ("The AI language-model service could not be reached, so I can't answer right now. "
                         f"Please try again in a moment. (Technical detail: {e})")

    # -- 1. routing -------------------------------------------------------------------------
    @start()
    def route(self):
        S, R = state.STATE, self.R
        S.step("Understanding")
        ok, reason = check_user_input(self.q)
        if not ok:
            R.decision, R.status, R.refused_by, R.answer = "refuse", "refused", "input_filter", reason
            return "refuse"
        try:
            lq, lsql = last_data_turn(self.history)
            last_data = f"Question: {lq}\nSQL: {lsql[:500]}" if lsql else "(none)"
            raw = self._kickoff(agents.router_crew(), {"history": self.history_text, "last_data": last_data,
                                                       "question": self.q})
        except LLMUnavailable as e:
            self._llm_error(e)
            R.decision = "error"
            return "error"
        obj = parse_json_obj(raw) or {}
        decision = str(obj.get("decision", "")).lower().strip()
        message = str(obj.get("message", "") or "").strip()
        if decision not in ("proceed", "clarify", "answer", "refuse"):
            decision = "clarify" if S.clarification else "proceed"   # unparseable -> guarded SQL path still applies
        override = ""
        if decision == "clarify":
            # Code-level safeguards against over-asking (small models invent doubts)
            if self.prev_clarified:
                prev_q = next((m["content"] for m in reversed(self.history[:-1]) if m.get("role") == "user"), "")
                override = f"{prev_q} (the user clarified: {self.q})"
            elif has_metric(self.q):
                lq, lsql = last_data_turn(self.history)
                override = self.q + (f"  (Context: the previous question was '{lq}' with SQL: {lsql[:300]})" if lsql else "")
            if override:
                decision = "proceed"
                S.clarification = ""
                obj["standalone_question"] = override
        if decision == "proceed" and not self.history and not has_metric(self.q) and len(self.q.split()) <= 8:
            # nothing to analyse in a short, first-turn, metric-free message: ask instead of guessing
            decision = "clarify"
            S.clarification = ("What would you like to look at: sales and revenue, orders and delivery, customer reviews, "
                               "payments, or products and sellers? And is there a breakdown you care about, such as by state, "
                               "category or month?")
        if decision == "refuse" and is_coverage_refusal(self.q, message):
            decision = "proceed"          # let the database answer (an empty result is a valid answer)
            obj["standalone_question"] = self.q
        R.decision = decision
        S.log(f"router: {decision}" + (" (code override)" if override else ""))
        if decision == "answer":
            R.answer = message or "I'm here to help you analyse the Olist data. Ask me about orders, delivery, payments, reviews, products or sellers."
        elif decision == "clarify":
            R.answer = S.clarification or message or "Could you tell me a little more about what you would like to know?"
        elif decision == "refuse":
            R.answer = message or "I can only help with read-only analysis of the Olist business data."
            R.refused_by = "router"
        else:
            R.standalone_question = str(obj.get("standalone_question", "") or "").strip() or self.q
        return decision

    @router(route)
    def decide(self, decision):
        return decision

    @listen("clarify")
    def do_clarify(self):
        self.R.status = "clarify"

    @listen("refuse")
    def do_refuse(self):
        self.R.status = "refused"

    @listen("answer")
    def do_answer(self):
        self.R.status = "direct"

    @listen("error")
    def do_error(self):
        return None

    # -- 2. analyst <-> validator retry loop (the cap is enforced here, in code) --------------
    @listen("proceed")
    def analyze(self):
        S, R = state.STATE, self.R
        question = R.standalone_question or self.q
        required = required_analysis(question)
        required_txt = (f"REQUIRED STEP: after run_sql you MUST call analyze_results with operation={required}; SQL alone is not enough "
                        "for this question.\n\n") if required else ""
        feedback_text = ""
        other_used = False
        approved = False
        last_problem = ""
        for attempt in range(config.MAX_RETRIES + 1):
            S.step("Querying" if attempt == 0 else "Revising")
            S.last_df, S.analysis_df, S.analysis_text, S.last_sql = None, None, "", ""
            S.analysis_ops.clear()
            fb = (f"FEEDBACK FROM THE PREVIOUS ATTEMPT (fix this): {feedback_text}\n\n" if feedback_text else "")
            try:
                self._kickoff(agents.analyst_crew(), {"question": question, "feedback": fb,
                                                      "schema": schema_info.SCHEMA_OVERVIEW,
                                                      "rules": schema_info.KEY_RULES, "required": required_txt})
            except LLMUnavailable as e:
                self._llm_error(e)
                return
            if S.fatal:
                R.status = "error"
                R.answer = ("I can't reach the database right now, so I can't answer this question. "
                            f"Please check the data source and try again. ({_sanitize(S.fatal)})")
                return
            if S.last_df is None:
                last_problem = (S.queries[-1]["error"] if S.queries and not S.queries[-1]["ok"]
                                else "no query result was produced")
                if S.failures > config.MAX_RETRIES or S.sql_calls >= config.MAX_SQL_CALLS:
                    break
                S.failures += 1
                feedback_text = ("You did not produce a successful run_sql result. Call run_sql with a valid "
                                 f"SELECT. Last problem: {last_problem}")
                continue

            if required and required not in S.analysis_ops:
                S.failures += 1
                last_problem = f"the required analysis step ({required}) was not performed"
                if S.failures > config.MAX_RETRIES:
                    break
                S.log(f"required analysis step '{required}' missing -> retry")
                feedback_text = (f"The question needs the analyze_results tool with operation={required}. Run run_sql to get the rows, "
                                 "then call analyze_results; do not try to compute it in SQL.")
                continue

            try:
                tables = validate_sql(S.last_sql).tables
            except GuardrailViolation:
                tables = []
            issue = review.policy_check(question, S.last_sql, tables)
            if issue:
                S.failures += 1
                S.log(f"policy check failed: {issue}")
                last_problem = f"policy: {issue}"
                if S.failures > config.MAX_RETRIES:
                    break
                feedback_text = issue
                continue

            S.step("Checking")
            try:
                raw = self._kickoff(agents.validator_crew(), {
                    "question": question, "sql": S.last_sql, "facts": result_facts(S.last_df, S.last_truncated),
                    "preview": result_preview(S.last_df),
                    "analysis": (f"ANALYSIS RESULT (computed by the analyze_results tool from the SQL rows above; the SQL is not "
                                 f"expected to contain it): {S.analysis_text}" if S.analysis_text else ""),
                    "schema": schema_info.SCHEMA_OVERVIEW, "rules": schema_info.KEY_RULES})
            except LLMUnavailable as e:
                self._llm_error(e)
                return
            obj = parse_json_obj(raw) or {}
            verdict = str(obj.get("verdict", "")).lower().strip()
            S.log(f"validator: {verdict or 'unparsed'} {str(obj.get('feedback', ''))[:200]}")
            R.validator_verdict = verdict or "unparsed"
            if verdict == "reject":
                accepted, why, used_other = review.verify_rejection(
                    obj, question, S.last_sql, tables, result_empty=len(S.last_df) == 0,
                    result_all_null=bool(len(S.last_df)) and bool(S.last_df.isna().all().all()),
                    analysis_done=bool(S.analysis_ops), other_used=other_used)
                S.log(f"validator objection {'ACCEPTED' if accepted else 'ignored'}: {why}")
                if not accepted:
                    R.validator_verdict = "approve (objection not verifiable)"
                    approved = True
                    break
                other_used = other_used or used_other
                R.validator_rejections += 1
                S.failures += 1
                feedback_text = str(obj.get("feedback", "") or "The reviewer rejected the result.")[:600]
                last_problem = f"reviewer: {feedback_text}"
                if S.failures > config.MAX_RETRIES:
                    break
                continue
            approved = True      # "approve" or an unparseable verdict (execution + guardrails already passed)
            break

        if approved:
            R.status = "approved"
        else:
            R.status = "failed"
            R.sql = S.last_sql or (S.queries[-1]["sql"] if S.queries else "")
            R.answer = ("I couldn't produce an answer I trust for this question after "
                        f"{config.MAX_RETRIES} retries, so I'm not showing a result. "
                        f"Last problem: {_sanitize(last_problem)}. "
                        "Try rephrasing the question or making it more specific.")

    # -- 3. presenter --------------------------------------------------------------------------
    @listen(analyze)
    def present(self):
        S, R = state.STATE, self.R
        if R.status != "approved":
            return
        S.step("Answering")
        df = S.last_df
        view = S.display_df
        analysis = f"ANALYSIS RESULT: {S.analysis_text}" if S.analysis_text else ""
        pref = chart_preference(self.q) or chart_preference(R.standalone_question)
        hint = {"none": "The user asked for NO chart. Do not call create_chart.",
                "": "None. Decide yourself whether a chart helps."}.get(pref, f"The user explicitly asked for a {pref} chart. Create it.")
        try:
            text = self._kickoff(agents.presenter_crew(), {
                "question": R.standalone_question or self.q, "facts": result_facts(view, S.last_truncated),
                "preview": result_preview(view), "analysis": analysis, "columns": list(view.columns),
                "chart_hint": hint})
        except LLMUnavailable as e:
            text = ""
            R.grounding_warnings.append(f"presenter unavailable: {e}")
        if not text:
            text = f"I found {len(view)} result row(s). The table below shows the details."
        # chart rules enforced in code
        fig = S.figure
        if pref == "none" or not chartable(view):
            fig = None
        elif fig is None and pref in ("bar", "line", "pie", "scatter"):
            try:
                fig = auto_chart(view, pref, "")
            except Exception:  # noqa: BLE001
                fig = None
        S.figure = fig
        if fig is not None and getattr(fig.layout, "meta", None) and fig.layout.meta.get("note"):
            text += f"\n\n({fig.layout.meta['note']})"
        R.answer = text
        R.status = "answered"
        R.sql = S.last_sql
        R.truncated = S.last_truncated
        R.grounding_warnings += ungrounded_numbers(text, view, S.analysis_text)


def run_question(question: str, history: list[dict] | None = None, inject: str = "",
                 on_step: Callable[[str], None] | None = None) -> Result:
    """Run one question end to end. Never raises: failures come back as Result.status == 'error'."""
    S = state.reset(question, inject=inject, on_step=on_step)
    t0 = time.time()
    flow = AnalyticsFlow(question, history)
    try:
        flow.kickoff()
    except Exception as e:  # last-resort safety net
        flow.R.status = "error"
        flow.R.answer = f"Something went wrong while answering ({type(e).__name__}: {_sanitize(e)}). Please try again."
    R = flow.R
    if not R.status:
        R.status = "error"
        R.answer = R.answer or "No answer was produced. Please try again."
    S = state.STATE
    if R.status == "answered":
        R.df = S.display_df
        R.figure = S.figure
        R.analysis_text = S.analysis_text
    R.tools_used, R.queries, R.steps, R.failures = list(S.tools_used), list(S.queries), list(S.steps), S.failures
    R.trace = list(S.trace)
    R.prompt_tokens, R.completion_tokens = flow.usage["prompt"], flow.usage["completion"]
    R.total_tokens, R.llm_calls = flow.usage["total"], flow.usage["calls"]
    R.cost_usd = estimate_cost(R.prompt_tokens, R.completion_tokens)
    R.latency_s = round(time.time() - t0, 2)
    _write_trace(question, R)
    return R


def _write_trace(question: str, R: "Result") -> None:
    """Append one JSON line per question to data/trace.log (disable with OLIST_TRACE=0). Never raises."""
    if not config.TRACE_ENABLED:
        return
    try:
        config.TRACE_PATH.parent.mkdir(parents=True, exist_ok=True)
        rec = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "question": question[:300], "status": R.status,
               "decision": R.decision, "failures": R.failures, "tokens": R.total_tokens, "latency_s": R.latency_s,
               "sql": (R.sql or "")[:800], "answer": (R.answer or "")[:300], "trace": R.trace}
        with config.TRACE_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass
