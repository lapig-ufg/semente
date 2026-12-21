"""Agno model construction — the only place agno model classes are built.

``config`` resolves provider + id only (engine-neutral); this module turns that
into an agno model instance. Kept out of ``configs/config.py`` so importing
the config does not transitively import agno (unblocks ``engine: bare`` without
agno installed). Provider selection goes through ``semente.models`` (the
provider registry); ``gemini_model``/``ollama_model`` are what the built-in
providers call for the agno engine.
"""

from __future__ import annotations

from semente.configs.config import config
from semente.models.thinking import gemini_thinking, ollama_think


def gemini_model(model_id: str, thinking=None):
    from agno.models.google import Gemini

    if config.GOOGLE_API_KEY is None:
        raise ValueError("GOOGLE_API_KEY environment variable must be set.")
    level, budget = gemini_thinking(thinking)
    extra = {}
    if level is not None:
        extra["thinking_level"] = level
    if budget is not None:
        extra["thinking_budget"] = budget
    return Gemini(id=model_id, temperature=0.4, api_key=config.GOOGLE_API_KEY, **extra)


def ollama_model(model_id: str, thinking=None):
    from agno.models.ollama import Ollama

    if config.OLLAMA_API_KEY is None and config.OLLAMA_HOST is not None:
        raise ValueError("OLLAMA_API_KEY environment variable must be set.")
    extra = {}
    think = ollama_think(thinking)
    if think is not None:
        extra["request_params"] = {"think": think}
    return Ollama(id=model_id, host=config.OLLAMA_HOST, api_key=config.OLLAMA_API_KEY, **extra)


def build_model(provider: str, model_id: str):
    """Back-compat shim: build an agno model through the provider registry."""
    from semente.backends.base import ModelSpec
    from semente.models import get_provider

    return get_provider(provider).build("agno", ModelSpec(provider, model_id))
