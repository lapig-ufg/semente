"""Semente core data types — engine-free.

The plain value objects the Harness pipeline exchanges with channels
and persists to the database: the response envelope (``StepOutput``), the
per-(user, session) conversation record (``AgentSession``) and the
SQLAlchemy-backed persistence (``SessionStore``).

Historical note: ``StepOutput`` keeps its name for compatibility with the
channels (WhatsApp/Streamlit read ``response.content``, ``response.images``,
``response.audio``, ...) and with the Streamlit debug panel.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from semente.logging import log_debug, log_error
from semente.schemas.interaction_assessment import InteractionAssessment


@dataclass
class StepOutput:
    """The agent run response: content plus media and metrics."""
    content: str = ""
    images: Optional[list] = None
    videos: Optional[list] = None
    audio: Optional[list] = None
    files: Optional[list] = None
    metrics: Optional[dict] = None
    stop: bool = False
    success: bool = True
    steps: Optional[list["StepOutput"]] = None
    step_name: Optional[str] = None
    # The run/turn id used in logs; set by Harness.run (API clients get it back).
    run_id: Optional[str] = None


@dataclass
class Session:
    """Per-(user, session) conversation state and history.

    ``session_state`` is the mutable dict shared by every Harness
    method during a run and persisted between runs; ``runs`` is the
    conversation history as ``[{"user": ..., "assistant": ..., "ts": ...}]``.
    """
    user_id: str
    session_id: str
    session_state: dict = field(default_factory=dict)
    runs: list[dict] = field(default_factory=list)
    # Per-turn assessment (satisfaction + topic check). Lives outside
    # ``session_state`` and is persisted in its own DB column.
    interaction_assessment: Optional[InteractionAssessment] = None

    def get_history(self, num_runs: Optional[int] = None) -> list[tuple[str, str]]:
        """Return ``(user, assistant)`` pairs, oldest first."""
        runs = self.runs if num_runs is None else self.runs[-num_runs:]
        return [(r.get("user", ""), r.get("assistant", "")) for r in runs]


class SessionStore:
    """Canonical session persistence: state + history pairs per (user, session)."""

    def __init__(self, session_factory, model):
        self.session_factory = session_factory
        self.model = model

    def get(self, user_id: Optional[str], session_id: str) -> Optional[dict]:
        from time import perf_counter

        started = perf_counter()
        db = self.session_factory()
        try:
            query = db.query(self.model).filter(self.model.session_id == session_id)
            if user_id is not None:
                query = query.filter(self.model.user_id == user_id)
            record = query.first()
            elapsed = (perf_counter() - started) * 1000
            if record is None:
                log_debug(f"session_store get miss in {elapsed:.0f}ms")
                return None
            log_debug(
                f"session_store get hit in {elapsed:.0f}ms "
                f"runs={len(record.runs or [])} "
                f"state={'yes' if record.session_state else 'no'}"
            )
            return {
                "session_state": record.session_state or {},
                "runs": record.runs or [],
                "interaction_assessment": (
                    InteractionAssessment.model_validate(record.interaction_assessment)
                    if record.interaction_assessment
                    else None
                ),
            }
        except Exception:
            log_error("SessionStore.get failed", exc_info=True)
            raise
        finally:
            db.close()

    def save(
        self,
        user_id: str,
        session_id: str,
        session_state: dict,
        runs: list,
        interaction_assessment: Optional[InteractionAssessment] = None,
    ) -> None:
        from time import perf_counter

        started = perf_counter()
        db = self.session_factory()
        try:
            record = db.query(self.model).filter(
                self.model.session_id == session_id,
                self.model.user_id == user_id,
            ).first()
            if record is None:
                record = self.model(session_id=session_id, user_id=user_id)
                db.add(record)
            record.session_state = session_state
            record.runs = runs
            record.interaction_assessment = (
                interaction_assessment.model_dump(mode="json")
                if interaction_assessment
                else None
            )
            db.commit()
            log_debug(
                f"session_store save in {(perf_counter() - started) * 1000:.0f}ms "
                f"runs={len(runs)}"
            )
        except Exception as exc:
            db.rollback()
            log_error(f"SessionStore.save failed: {type(exc).__name__}: {exc}", exc_info=True)
        finally:
            db.close()

    def list_sessions(self, user_id: str) -> list[str]:
        """Return session ids for a user, most recently updated first."""
        from time import perf_counter

        started = perf_counter()
        db = self.session_factory()
        try:
            records = (
                db.query(self.model)
                .filter(self.model.user_id == user_id)
                .order_by(self.model.updated_at.desc())
                .all()
            )
            log_debug(
                f"session_store list in {(perf_counter() - started) * 1000:.0f}ms "
                f"user={user_id[:12]} sessions={len(records)}"
            )
            return [r.session_id for r in records]
        except Exception:
            log_error("SessionStore.list_sessions failed", exc_info=True)
            raise
        finally:
            db.close()