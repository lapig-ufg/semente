"""Semente core — the engine-free agent pipeline.

External interface:
    Harness  -- the single-object pipeline the channels call.
    get_harness     -- manifest + domain + prompts loading, cached singleton.
    build_harness   -- same, but a fresh instance (used for explicit gates).
    StepOutput    -- the run response envelope (content, media, metrics).
    Session       -- per-(user, session) state and history record.
    SessionStore  -- SQLAlchemy-backed session persistence.
"""

from semente.core.harness import Harness, build_harness, get_harness
from semente.core.types import Session, SessionStore, StepOutput

__all__ = [
    "Harness",
    "get_harness",
    "build_harness",
    "StepOutput",
    "Session",
    "SessionStore",
]