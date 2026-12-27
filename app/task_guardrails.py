"""CrewAI task guardrails: one per task, passed to `Task(guardrail=...)`.

A guardrail receives the agent's TaskOutput and returns (True, text) to accept (the text becomes the task
output seen by the next agent) or (False, message) to make CrewAI send the SAME agent back with that message.

They check only general properties (valid structure, a successful query exists, the planned analysis ran,
numbers are traceable, ...). None of them looks for particular benchmark questions.

Every guardrail counts its own rejections and accepts in the end, so CrewAI never raises for an exhausted
budget; the outcome is recorded in the Flow state instead.  A retry replaces the task's original context, so
every rejection message repeats what the agent needs.
"""
from __future__ import annotations

import json
import re

import pandas as pd

from app import config
from app.grounding import ungrounded_numbers
from app.join_check import fanout_problem
from app.state import Plan, RunContext

DECISIONS = ("proceed", "clarify", "answer", "refuse")
CHARTS = ("auto", "none", "bar", "line", "pie", "scatter")
ANALYSES = ("none", "correlation", "percentile", "moving_average", "growth_rate", "pivot")
ROUTER_RETRIES = 2
VALIDATOR_RETRIES = 1
PRESENTER_RETRIES = 2
_HEX_ID = re.compile(r"\b[0-9a-f]{32}\b")


def parse_json_obj(text: str) -> dict | None:
    if not text:
        return None
    t = re.sub(r"```(?:json)?", "", text).strip()
    for cand in (t, t[t.find("{"): t.rfind("}") + 1] if "{" in t and "}" in t else ""):
        try:
            obj = json.loads(cand)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(obj, dict):
            return obj
    return None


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


def result_preview(df: pd.DataFrame, rows: int) -> str:
    if df is None or df.empty:
        return "(no rows)"
    out = df.head(rows).round(4).to_csv(index=False).strip()
    if len(df) > rows:
        out += f"\n(you see the first {rows} of {len(df)} rows; the user sees all of them in a table)"
    return out


def evidence(ctx: RunContext) -> str:
    """What the Validator and Presenter get: facts produced by tools, not the Analyst's retelling."""
    S = ctx.state
    df = S.result.to_df()
    parts = [f"QUESTION: {S.plan.standalone_question}",
             f"EXECUTED SQL:\n{S.sql}",
             f"RESULT FACTS: {result_facts(df, S.truncated)}",
             f"RESULT PREVIEW:\n{result_preview(df, config.EVIDENCE_ROWS)}"]
    if S.analysis_text:
        parts.append("ANALYSIS RESULT (computed by the analyze_results tool from the rows above; the SQL is not "
                     f"expected to contain it): {S.analysis_text}")
        if S.analysis_table is not None:
            parts.append(f"TABLE AFTER ANALYSIS:\n{result_preview(S.analysis_table.to_df(), config.EVIDENCE_ROWS)}")
            parts.append(f"Columns for charts: {S.analysis_table.columns}")
    fanout = fanout_problem(S.sql) if S.fanout_warned else ""
    if fanout:
        parts.append(f"STRUCTURAL WARNING (check this carefully): {fanout}")
    if S.analyst_notes:
        parts.append(f"ANALYST NOTES: {S.analyst_notes[:800]}")
    return "\n\n".join(parts)


# ------------------------------------------------------------------------------------------- Router
def router_guardrail(ctx: RunContext, previous_was_clarification: bool, history_text: str):
    seen = {"rejections": 0, "self_checked": False}

    def guard(output):
        S = ctx.state
        obj = parse_json_obj(output.raw) or {}
        decision = str(obj.get("decision", "")).lower().strip()
        reply = str(obj.get("reply", "") or "").strip() or S.plan.reply
        standalone = str(obj.get("standalone_question", "") or "").strip()
        chart = str(obj.get("chart", "") or "auto").lower().strip()
        analysis = str(obj.get("analysis", "") or "none").lower().strip()

        problem = ""
        if decision not in DECISIONS:
            problem = f"Return ONE JSON object whose 'decision' is one of {', '.join(DECISIONS)}."
        elif decision == "clarify" and previous_was_clarification:
            problem = "You already asked for clarification last turn. Use decision proceed with a sensible assumption."
        elif decision == "clarify" and not reply:
            problem = "For 'clarify', put your question in 'reply'."
        elif decision == "clarify" and not seen["self_checked"]:
            seen["self_checked"] = True
            problem = ("Check your clarification once. If the message (or the conversation) names something to measure "
                       "or list, and every missing detail has a default, the decision is proceed. Keep clarify only "
                       "if you truly cannot tell what to query.")
        elif decision == "answer" and ungrounded_numbers(reply, None, history_text + " " + S.question):
            problem = "An 'answer' reply must not state data figures. If figures are needed, decide proceed."

        if problem and seen["rejections"] < ROUTER_RETRIES:
            seen["rejections"] += 1
            ctx.log(f"router guardrail: {problem}")
            return False, f"{problem}\nThe latest user message was: {S.question}"

        if decision not in DECISIONS or (problem and decision == "clarify" and previous_was_clarification):
            decision = "proceed"                       # safe: every query still passes the SQL guardrails
        if decision == "answer" and problem:
            decision = "proceed"
        S.plan = Plan(decision=decision, reply=reply,
                      standalone_question=(standalone or S.question) if decision == "proceed" else "",
                      chart=chart if chart in CHARTS else "auto",
                      analysis=analysis if analysis in ANALYSES else "none")
        ctx.log(f"router: {decision}" + (f" | analysis={S.plan.analysis}" if S.plan.analysis != "none" else ""))
        return True, S.plan.model_dump_json()

    return guard


# ------------------------------------------------------------------------------------------- Analyst
def analyst_guardrail(ctx: RunContext):
    def give_up(reason: str):
        S = ctx.state
        S.analyst_ok = False
        S.last_problem = reason
        return True, f"NO VERIFIED RESULT: {reason}"

    def guard(output):
        S = ctx.state
        if S.fatal:
            return give_up(S.fatal)

        def retry(message: str):
            S.failures += 1
            S.last_problem = message
            ctx.log(f"analyst guardrail: {message}")
            if S.failures > config.MAX_RETRIES:
                return give_up(message)
            return False, (f"{message}\nQUESTION: {S.plan.standalone_question}\n"
                           f"Planned analysis operation: {S.plan.analysis}")

        if S.result is None:
            if S.failures > config.MAX_RETRIES or S.sql_calls >= config.MAX_SQL_CALLS:
                return give_up(S.last_problem or "no query result was produced")
            return retry("You did not produce a successful run_sql result. Call run_sql with a valid SELECT."
                         + (f" Last problem: {S.last_problem}" if S.last_problem else ""))
        if S.plan.analysis != "none" and S.plan.analysis not in S.analysis_ops:
            return retry(f"The required analysis step was not performed. After run_sql you must call "
                         f"analyze_results with operation={S.plan.analysis}.")
        fanout = fanout_problem(S.sql)
        if fanout and not S.fanout_warned:             # raised once; the Analyst may defend the query
            S.fanout_warned = True
            return retry(f"{fanout} Aggregate that table per order_id in a subquery first. If the multiplication "
                         "is really what the question needs, keep the query and explain why.")
        S.analyst_ok = True
        S.analyst_notes = (output.raw or "").strip()
        return True, evidence(ctx)

    return guard


# ------------------------------------------------------------------------------------------- Validator
def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def validator_guardrail(ctx: RunContext):
    seen = {"rejections": 0}

    def guard(output):
        S = ctx.state
        obj = parse_json_obj(output.raw) or {}
        verdict = str(obj.get("verdict", "")).lower().strip()
        feedback = str(obj.get("feedback", "") or "").strip()[:600]
        quote = _norm(str(obj.get("evidence", "") or ""))
        df = S.result.to_df()
        problem = ""
        if verdict not in ("approve", "reject"):
            problem = "Return ONE JSON object with verdict approve or reject."
        elif verdict == "reject":
            empty = df.empty or bool(df.isna().all().all())
            quoted = len(quote) >= 6 and (quote in _norm(S.sql) or quote in _norm(result_preview(df, config.EVIDENCE_ROWS)))
            if not feedback:
                problem = "A rejection needs 'feedback' saying what to change."
            elif not (quoted or empty):
                problem = ("Your 'evidence' is not an exact fragment of the SQL or the result preview. Quote the part "
                           "that is wrong (for a missing condition, the FROM or WHERE clause where it belongs), or "
                           "approve.")
        if problem and seen["rejections"] < VALIDATOR_RETRIES:
            seen["rejections"] += 1
            ctx.log(f"validator guardrail: {problem}")
            return False, f"{problem}\n\n{evidence(ctx)}"

        if problem:                                    # still unusable: do not let it block, but say so
            S.verdict, S.validator_verdict = "approve", "approve (review inconclusive)"
            S.warnings.append("review inconclusive: " + (feedback or "the reviewer gave no usable verdict"))
        elif verdict == "approve":
            S.verdict, S.validator_verdict = "approve", "approve"
        else:
            S.verdict, S.validator_verdict = "reject", "reject"
            S.validator_feedback = feedback
            S.validator_rejections += 1
            S.failures += 1
            S.last_problem = f"reviewer: {feedback}"
        ctx.log(f"validator: {S.validator_verdict} {feedback[:200]}")
        return True, json.dumps({"verdict": S.verdict, "feedback": feedback})

    return guard


# ------------------------------------------------------------------------------------------- Presenter
def presenter_guardrail(ctx: RunContext):
    seen = {"rejections": 0}

    def guard(output):
        S = ctx.state
        text = (output.raw or "").strip()
        view = S.display_table.to_df()
        context = " ".join([S.plan.standalone_question, S.question, S.analysis_text, str(config.EVIDENCE_ROWS),
                            str(config.MAX_ROWS) if S.truncated else ""])
        unknown = ungrounded_numbers(text, view, context)
        problems = []
        if not text:
            problems.append("The answer is empty.")
        if unknown:
            problems.append(f"These numbers are not in the verified result: {', '.join(unknown[:8])}. "
                            "Use only numbers from the result.")
        if _HEX_ID.search(text):
            problems.append("Do not write raw identifiers; refer to 'the top seller', 'the second product', etc.")
        if S.plan.chart not in ("auto", "none") and not S.figure_json and len(view) >= 2 and view.shape[1] >= 2:
            if "create_chart" not in S.tools_used:
                problems.append(f"The user asked for a {S.plan.chart} chart. Call create_chart.")
        if problems and seen["rejections"] < PRESENTER_RETRIES:
            seen["rejections"] += 1
            ctx.log("presenter guardrail: " + " ".join(problems))
            return False, " ".join(problems) + "\n\n" + evidence(ctx)
        if unknown:
            S.warnings.append("unverified numbers: " + ", ".join(unknown[:8]))
        text = _HEX_ID.sub("[id]", text) or f"I found {len(view)} result row(s). The table below shows the details."
        return True, text

    return guard
