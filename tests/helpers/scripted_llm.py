"""A fake LLM for offline tests. It speaks CrewAI's text (ReAct) protocol, so the REAL CrewAI agent loop,
tools, tasks, crews and flow run unchanged; only the model's words are scripted.

Behaviour is driven by a module-level SCRIPT dict:  role -> callable(ctx) -> str
ctx has: role, messages (list of dicts), calls (how many times this role was called in this question),
         last (text of the last message), observations (list of 'Observation:' payloads seen so far)
"""
from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

from crewai import BaseLLM

SCRIPT: dict[str, Any] = {}
CALLS: dict[str, int] = defaultdict(int)


def reset(script: dict | None = None):
    SCRIPT.clear()
    SCRIPT.update(script or {})
    CALLS.clear()


def react(tool: str, args: dict, thought: str = "Working on it.") -> str:
    return f"Thought: {thought}\nAction: {tool}\nAction Input: {json.dumps(args)}"


def final(text: str) -> str:
    return f"Thought: I now know the final answer\nFinal Answer: {text}"


def _text(m) -> str:
    c = m.get("content") if isinstance(m, dict) else str(m)
    if isinstance(c, list):
        c = " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    return c or ""


class ScriptedLLM(BaseLLM):
    llm_type: str = "scripted"

    def call(self, messages, tools=None, callbacks=None, available_functions=None,
             from_task=None, from_agent=None, response_model=None):
        msgs = [{"role": "user", "content": messages}] if isinstance(messages, str) else list(messages)
        role = getattr(from_agent, "role", None) or "unknown"
        CALLS[role] += 1
        texts = [_text(m) for m in msgs]
        obs = [t.split("Observation:", 1)[1].strip() for m, t in zip(msgs, texts)
               if m.get("role") == "assistant" and "Observation:" in t]
        ctx = {"role": role, "messages": msgs, "calls": CALLS[role], "last": texts[-1] if texts else "",
               "observations": obs, "all_text": "\n".join(texts)}
        handler = SCRIPT.get(role)
        if handler is None:
            return final("{}")
        return handler(ctx)

    def supports_function_calling(self) -> bool:
        return False

    def supports_stop_words(self) -> bool:
        return True

    def get_context_window_size(self) -> int:
        return 100000


def get_scripted_llm():
    return ScriptedLLM(model="scripted-model")


# ---------------------------------------------------------------- ready-made role scripts
def router_says(**plan):
    plan.setdefault("decision", "proceed")
    return lambda ctx: final(json.dumps(plan))


def analyst_runs(*queries):
    """Run each query in turn (one per attempt), then finish."""
    def h(ctx):
        if not ctx["observations"]:
            attempt = h.attempt
            h.attempt += 1
            return react("run_sql", {"query": queries[min(attempt, len(queries) - 1)]})
        return final("Computed.")
    h.attempt = 0
    return h


def validator_approves(ctx):
    return final(json.dumps({"verdict": "approve"}))


def presenter_says(text="Here is the result. Assumptions: all dates."):
    return lambda ctx: final(text)


def script(sql="SELECT order_status, COUNT(*) AS n FROM orders GROUP BY 1 ORDER BY 1", **overrides):
    """A full, well-behaved set of agents; override any role by keyword (router, analyst, validator, presenter)."""
    reset({
        "Router": overrides.get("router", router_says(standalone_question="orders by status")),
        "Senior Data Analyst": overrides.get("analyst", analyst_runs(sql)),
        "Result Validator": overrides.get("validator", validator_approves),
        "Presenter": overrides.get("presenter", presenter_says()),
    })
