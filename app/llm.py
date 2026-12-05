"""LLM factory. The model name comes from OLIST_MODEL (default gpt-4o-mini)."""
from __future__ import annotations

import importlib
import os

from app import config


def get_llm():
    """Return the CrewAI LLM. OLIST_LLM_BACKEND=scripted is a TEST-ONLY switch used by the automated tests."""
    if os.getenv("OLIST_LLM_BACKEND") == "scripted":
        mod = importlib.import_module("tests.scripted_llm")
        return mod.get_scripted_llm()
    from crewai import LLM
    return LLM(model=config.MODEL, temperature=config.TEMPERATURE)


def estimate_cost(prompt_tokens: int, completion_tokens: int, model: str | None = None) -> float:
    model = (model or config.MODEL).split("/")[-1]
    pin, pout = config.PRICES.get(model, (0.0, 0.0))
    return round(prompt_tokens / 1e6 * pin + completion_tokens / 1e6 * pout, 6)
