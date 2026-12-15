"""Engine backend registry — selects the backend by name.

Resolution order: an explicit argument (the main agent passes the manifest's
engine) > the pinned engine (``set_engine``, called once by ``get_harness``
after loading the manifest so sub-agents built at module import time honor
it) > the ``SEMENTE_ENGINE`` env var > ``agno``.
"""

from __future__ import annotations

import os

from semente.backends.base import EngineBackend
from semente.logging import log_debug

_pinned_engine: str | None = None


def set_engine(engine: str | None) -> None:
    """Pin the app's engine (from the manifest ``engine`` field).

    Called by ``get_harness`` before any sub-agent module is imported, so
    every ``get_backend()`` call in the app resolves to the same engine.
    """
    global _pinned_engine
    _pinned_engine = engine or None
    log_debug(f"engine pinned: {_pinned_engine or '<unset>'}")


def _resolve(engine: str | None) -> tuple[str, str]:
    """Return ``(engine_name, resolution_source)`` for a backend request."""
    if engine:
        return engine, "explicit"
    if _pinned_engine:
        return _pinned_engine, "pinned"
    env_engine = os.getenv("SEMENTE_ENGINE")
    if env_engine:
        return env_engine, "env"
    return "agno", "default"


def get_backend(engine: str | None = None) -> EngineBackend:
    name, source = _resolve(engine)
    log_debug(f"backend engine={name} source={source}")

    if name == "agno":
        from semente.backends.agno import AgnoBackend

        return AgnoBackend()

    if name == "adk":
        from semente.backends.adk import AdkBackend

        return AdkBackend()

    if name == "bare":
        from semente.backends.bare import BareBackend

        return BareBackend()

    raise ValueError(f"Unknown engine: {name!r} (available: agno, adk, bare)")
