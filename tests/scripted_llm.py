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


def count_sql(ctx) -> str:
    """A count query that obeys the delivered-filter policy for the question the Analyst was given."""
    from app.review import needs_delivered_filter
    text = ctx["all_text"]
    q = text.split("QUESTION:")[1].split("\n")[0] if "QUESTION:" in text else ""
    base = "SELECT COUNT(*) AS n FROM orders"
    return base + (" WHERE order_status = 'delivered'" if needs_delivered_filter(q, base) else "")
