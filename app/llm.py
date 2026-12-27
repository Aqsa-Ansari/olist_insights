"""LLM factory. The model name comes from OLIST_MODEL (default gpt-4o-mini)."""
from __future__ import annotations

from typing import Callable

from app import config

_factory: Callable | None = None


def set_llm_factory(factory: Callable | None) -> None:
    """Replace the model (used by the offline tests). None restores OpenAI."""
    global _factory
    _factory = factory


def get_llm():
    if _factory is not None:
        return _factory()
    from crewai import LLM
    return LLM(model=config.MODEL, temperature=config.TEMPERATURE, seed=config.SEED, timeout=config.LLM_TIMEOUT_S)


def estimate_cost(prompt_tokens: int, completion_tokens: int, model: str | None = None) -> float:
    model = (model or config.MODEL).split("/")[-1]
    pin, pout = config.PRICES.get(model, (0.0, 0.0))
    return round(prompt_tokens / 1e6 * pin + completion_tokens / 1e6 * pout, 6)
