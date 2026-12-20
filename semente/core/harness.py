"""Harness — the single-object pipeline for one conversation turn.

``Harness.arun()`` is the canonical async pipeline; ``Harness.run()`` is the
sync facade used by Streamlit (and legacy callers). Each stage is a private
method whose return value is passed explicitly to the next call.

Pipeline (feature toggles from the manifest ``features`` in parentheses):

    _input_preprocessing   media -> text, geo files -> GeoInput (always)
    _run_input_guardrails  pluggable guardrail chain: redaction or a
                           blocked turn with a reply (guardrails)
    _needs_onboarding      terms (terms-acceptance) + first contact
                           (first-contact) + profile gate
    ├─ True:  _run_welcoming_agent
    └─ False: _summarize_conversation (summarization)
              _process_feedback      (interaction-assessment; returns whether a
                                       remediation cycle is open: frustration
                                       detected and the user did not change
                                       the topic)
              _run_single_agent      (always; sees summary + history; gets a
                                       "generate a better answer" instruction
                                       appended when the cycle is open)
              _generate_apology      (part of the feedback loop: apology,
                                      new answer and evaluation request)
    _finalize_output       audio transcripts -> synthesized voice (tts)
    _persist_session       state + history back to the store
    _finalize_pending_history  closed DPO cycle -> ``history`` on the row

The DPO feedback works in two turns. On frustration (turn n) the rejected
half is registered right away (NegativeFeedback: ``prompt`` + ``rejected``,
``chosen`` empty, ``approved`` unset) and ``assessment.pending`` carries the
record id plus the replacement answer after the agent runs — and
``cycle_start``, the index where the cycle began. On the next turn, if the
user evaluates the new answer positively, the stored row is completed with
``chosen`` (approved); on a negative evaluation the row is kept as a failed
remediation (not for training). Either way the pending is marked closed and
the cycle's history is written onto the row when the turn ends.

Media/summary/feedback/persona agents are imported lazily *inside* the
methods: their modules build agents at import time, so they must only be
imported after the language/prompts dir has been applied (``get_harness``).
"""

from __future__ import annotations

import asyncio
import importlib
import json
import re
from pathlib import Path
from typing import Any, Optional

from semente.async_utils import arun_agent, maybe_await, run_sync
from semente.backends.base import AgentInput
from semente.components import select_enabled, with_builtins
from semente.configs.prompts import set_prompts_dir
from semente.core.types import Session, SessionStore, StepOutput
from semente.gates.base import GateChain, GatePhase, GateResult
from semente.gates.policy.guardrails.base import GuardrailChain, GuardrailContext, GuardrailResult
from semente.logging import (
    bind_run,
    log_debug,
    log_error,
    log_info,
    log_warning,
    stage,
)
from semente.manifest import Manifest
from semente.schemas.input_manager import InputManager
from semente.schemas.interaction_assessment import (
    InteractionAssessment,
    PendingFeedback,
)
from semente.schemas.user_persona import (
    is_persona_complete,
    is_persona_field_informed,
)
from semente.schemas.workflow_state import WorkflowState
from semente.services.session_migration import migrate_session_state
from semente.tools.types import File, Video
from semente.tools.types import File, GeoInput, Input

# ---------------------------------------------------------------------------
# Geo intake helpers
# ---------------------------------------------------------------------------

SUMMARY_THRESHOLD = 6
HISTORY_WINDOW = 4

# Default fallback satisfaction level when the evaluation agent fails.
_DEFAULT_SATISFACTION = {
    "level": 3,
    "level_message": "Neutral (default)",
    "changed_topic": False,
}

# Appended to the agent input on the turn that opens a remediation cycle:
# the user disliked the last answer but stayed on the topic. The agent
# should genuinely retry, never apologize (the apology is a separate step),
# and move on to the next topic only when no better answer is possible.
_REMEDIATION_INSTRUCTION = (
    "<feedback_instruction>\n"
    "ATTENTION: the user rated the previous answer poorly and did NOT change the topic.\n"
    "Generate a better answer for the last question, fixing the reported problem.\n"
    "Do NOT apologize and do NOT mention the dissatisfaction — deliver only the new answer.\n"
    "If there is no way to generate a better answer, move on to the next topic.\n"
    "</feedback_instruction>"
)


def _file_name(file: File) -> str:
    """Resolves the filename of a Semente ``File`` (name, filename or filepath)."""
    name = file.name or file.filename
    if name:
        return str(name)
    if file.filepath:
        return Path(str(file.filepath)).name
    return ""


def _file_content(file: File) -> bytes:
    """Resolves the content of a Semente ``File`` (inline bytes or filepath)."""
    if file.content:
        return file.content
    if file.filepath:
        try:
            return Path(file.filepath).read_bytes()
        except OSError as error:
            log_error(f"could not read file {file.filepath}: {error}", exc_info=True)
    return b""


def _geo_input_id(filename: str | None) -> str:
    """Stable, marker-safe identifier for a file-backed GeoInput."""
    stem = Path(filename or "").stem
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_")
    return safe or "geojson"


def _short_id(value: str | None) -> str:
    """Truncated identity for logs (never the full user/session id)."""
    return (value or "-")[:12]


def _input_shape(
    input: Any,
    images: Optional[list],
    videos: Optional[list],
    audio: Optional[list],
    files: Optional[list],
) -> str:
    """One-line input inventory for the turn-start log."""
    if input is None:
        text_len = 0
    elif isinstance(input, str):
        text_len = len(input)
    else:
        text_len = len(str(input))
    return (
        f"text={text_len}c img={len(images or [])} aud={len(audio or [])} "
        f"vid={len(videos or [])} file={len(files or [])}"
    )


def _geo_input_context(geo: GeoInput | None) -> str:
    """Small system-context block announcing the current run's GeoInput."""
    if geo is None:
        return ""

    summary = geo.summary()
    attributes = [f'id="{geo.id}"', f'source="{geo.source}"']
    if geo.filename:
        attributes.append(f'filename="{geo.filename}"')
    if summary.get("type"):
        attributes.append(f'type="{summary["type"]}"')
    if summary.get("features"):
        attributes.append(f'features="{summary["features"]}"')
    layers = summary.get("layers") or []
    if layers:
        attributes.append(f'layers="{",".join(str(layer) for layer in layers)}"')
    if summary.get("polygons"):
        attributes.append(f'polygons="{summary["polygons"]}"')
    geometries = summary.get("geometries") or []
    if geometries:
        attributes.append(f'geometries="{",".join(geometries)}"')

    return (
        "A geospatial input is available for this run:\n"
        f"<geo_input {' '.join(attributes)}/>\n"
        "Tools read it from run_context.input.geo. Do not ask the user to "
        "resend the file and do not copy GeoJSON into tool arguments."
    )


def _convert_geo_files(
    files: list[File],
) -> tuple[list[GeoInput], list[str], list[File]]:
    """Converts supported geospatial files to :class:`GeoInput` objects.

    Returns:
        Tuple ``(converted, errors, non_geo_files)``. ``non_geo_files`` keeps
        the attachments that were not geospatial so they can travel in
        ``Input.files``; geospatial documents are never put there.
    """
    from semente.services.geospatial.geojson_io import (
        SHAPEFILE_EXTENSIONS,
        SUPPORTED_EXTENSIONS,
        GeoFileError,
        UnsupportedFormatError,
        convert_geo_file_to_geojson,
        geopandas_import_available,
        parse_geojson_object,
        resolve_geo_filename,
        save_debug_json,
    )

    converted: list[GeoInput] = []
    errors: list[str] = []
    non_geo_files: list[File] = []

    for file in files:
        filename = _file_name(file)
        content = _file_content(file)
        if not content:
            continue

        suffix = Path(filename).suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            # WhatsApp may omit the filename; sniff the file type from its
            # magic bytes. Files that are not geospatial travel as ordinary
            # attachments.
            resolved = resolve_geo_filename(filename, content)
            if Path(resolved).suffix.lower() not in SUPPORTED_EXTENSIONS:
                non_geo_files.append(file)
                continue
            filename = resolved
            suffix = Path(filename).suffix.lower()

        if suffix in SHAPEFILE_EXTENSIONS:
            errors.append(
                "Shapefile files (.shp/.shx/.dbf/.prj/.cpg) must be sent "
                "inside a .zip or .rar together with all shapefile components."
            )
            continue

        geojson_bytes: Optional[bytes] = None
        geojson_obj: Optional[dict] = None

        # GeoJSON is plain JSON: parse it without the optional geo stack.
        if suffix in (".geojson", ".json"):
            try:
                geojson_obj = parse_geojson_object(content)
                geojson_bytes = json.dumps(
                    geojson_obj, ensure_ascii=False
                ).encode("utf-8")
            except Exception:
                log_debug(
                    f"geojson parse failed for {filename}; falling back to conversion",
                    exc_info=True,
                )
                geojson_obj = None

        if geojson_obj is None:
            if not geopandas_import_available():
                errors.append(
                    "Geospatial file support is not installed on the server. "
                    "Send the file as GeoJSON."
                )
                continue
            try:
                geojson_bytes = convert_geo_file_to_geojson(content, filename)
                geojson_obj = parse_geojson_object(geojson_bytes)
            except UnsupportedFormatError:
                non_geo_files.append(file)
                continue
            except GeoFileError as error:
                log_error(f"geojson conversion failed for {filename}: {error}", exc_info=True)
                errors.append(str(error))
                continue
            except Exception as error:  # pragma: no cover - defensive
                log_error(
                    f"unexpected geojson conversion failure for {filename}: {error}",
                    exc_info=True,
                )
                errors.append(
                    "An unexpected error occurred while processing the uploaded "
                    "file. Try again with a different file."
                )
                continue

        if geojson_obj is None or geojson_bytes is None:
            errors.append(
                "The uploaded geospatial file could not be interpreted. "
                "Check the file and try again."
            )
            continue

        input_id = _geo_input_id(filename)
        debug_path = save_debug_json(
            geojson_bytes, f"input_converted_{input_id}"
        )
        if debug_path:
            log_debug(f"converted geojson saved for debugging: {debug_path}")

        converted.append(
            GeoInput(
                id=input_id,
                geojson=geojson_obj,
                source="file",
                filename=filename,
                content=geojson_bytes,
            )
        )

    return converted, errors, non_geo_files


# ---------------------------------------------------------------------------
# Harness
# ---------------------------------------------------------------------------

class Harness:
    """The whole conversation pipeline as a single object.

    Args:
        agent: The single backend agent built from the DomainSpec.
        welcoming_agent: The onboarding agent (terms, persona or greeting-only
            stage, depending on the feature toggles).
        manifest: The parsed ``semente.yaml`` — name and feature toggles.
        store: Optional :class:`SessionStore` for cross-run persistence.
        guardrails: The :class:`GuardrailChain` composed from the domain's
            ``DomainSpec.guardrails`` — one chain re-used by the pipeline, the
            channels (door redaction/masking), and the persistence sanitization.
        gates: Optional :class:`GateChain` of registered gates, already
            filtered by the enable/disable layers.
        domain_spec: The loaded ``DomainSpec`` (kept for component
            enable/disable resolution by ``build_app``).
    """

    def __init__(
        self,
        agent: Any,
        welcoming_agent: Any,
        manifest: Manifest,
        store: Optional[SessionStore] = None,
        guardrails: Optional["GuardrailChain"] = None,
        gates: Optional["GateChain"] = None,
        domain_spec: Any = None,
    ):
        self.agent = agent
        self.welcoming_agent = welcoming_agent
        self.name = manifest.name
        self.features = manifest.features or {}
        self.base_dir = manifest.source_dir or Path.cwd()
        self.store = store
        self.guardrails = guardrails or GuardrailChain([])
        self.gates = gates or GateChain([])
        self.domain_spec = domain_spec

    # ------------------------------------------------------------------
    # Public entry points
    # ------------------------------------------------------------------

    @property
    def _chain(self) -> Optional[GuardrailChain]:
        """The active guardrail chain (feature toggle + non-empty list)."""
        if not self.guardrails.enabled:
            return None
        if not self.features.get("guardrails", True):
            return None
        return self.guardrails

    def redact(self, text: str) -> tuple[str, list[str]]:
        """Door redaction for the channels: ``(text, removed types)``.

        The channel is the only place raw text touches logs, cache, or the
        persistence layer *before* the pipeline — so it redacts here, through
        the same chain the pipeline will use.
        """
        chain = self._chain
        if chain is None:
            return text or "", []
        result = chain.redact(GuardrailContext(text=text or "", source="channel"))
        return result.text, result.removed

    def mask(self, text: str) -> str:
        """Log masking through the active chain (identity when off)."""
        chain = self._chain
        if chain is None:
            return text or ""
        return chain.mask(text or "")

    # ------------------------------------------------------------------
    # Public entry points
    # ------------------------------------------------------------------

    def run(
        self,
        *,
        user_id: str,
        session_id: str,
        input: Any = None,
        images: Optional[list] = None,
        videos: Optional[list] = None,
        audio: Optional[list] = None,
        files: Optional[list] = None,
        session_state: Optional[dict] = None,
        stream: bool = False,
        channel: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> StepOutput:
        """Synchronous facade over :meth:`arun` (Streamlit/legacy callers)."""
        return run_sync(
            self.arun(
                user_id=user_id,
                session_id=session_id,
                input=input,
                images=images,
                videos=videos,
                audio=audio,
                files=files,
                session_state=session_state,
                stream=stream,
                channel=channel,
                run_id=run_id,
            )
        )

    async def arun(
        self,
        *,
        user_id: str,
        session_id: str,
        input: Any = None,
        images: Optional[list] = None,
        videos: Optional[list] = None,
        audio: Optional[list] = None,
        files: Optional[list] = None,
        session_state: Optional[dict] = None,
        stream: bool = False,
        channel: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> StepOutput:
        """Run one full conversation turn (async pipeline).

        Args:
            user_id / session_id: Persistence coordinates.
            input: Raw user input (text or JSON-serializable value).
            images/videos/audio/files: Semente media objects.
            session_state: Initial state (used only when the store has none).
            stream: Kept for interface compatibility; runs synchronously.
            channel: Optional channel label (``streamlit``, ``whatsapp``, …)
                shown in every log line of this turn.
            run_id: Optional caller-supplied run id (the logs use it too); a
                short UUID is generated when omitted.

        Returns:
            The final :class:`StepOutput` (content, media, metrics).
        """
        from time import perf_counter
        from uuid import uuid4

        if stream:
            log_debug("Harness.run(stream=True): running synchronously.")

        turn_id = run_id or uuid4().hex[:8]
        started = perf_counter()
        with bind_run(turn_id, channel):
            log_info(
                f"turn start user={_short_id(user_id)} session={_short_id(session_id)} "
                f"{_input_shape(input, images, videos, audio, files)} "
                f"{self._feature_flags()}"
            )
            try:
                session: Session = await asyncio.to_thread(
                    self._load_session, user_id, session_id, session_state
                )

                user_text, run_input = await self._input_preprocessing(
                    input, images, audio, files, videos
                )

                gate_block: Optional[GateResult] = None
                if self.gates.enabled:
                    gate_result = self._run_input_gates(user_text, session, channel)
                    user_text = gate_result.text
                    run_input.input = user_text
                    if gate_result.blocked:
                        gate_block = gate_result

                guardrail_block: Optional[GuardrailResult] = None
                if gate_block is None and self.features.get("guardrails", True):
                    user_text, guardrail_block = self._run_input_guardrails(user_text, session)
                    run_input.input = user_text
        if guardrail_block is not None:
            final = StepOutput(content=guardrail_block.response or "")
        elif self._needs_onboarding(session.session_state, user_id):
            final = self._run_welcoming_agent(session, user_text, images, audio)
            # terminou a identificação neste turno → manda o tutorial
            if not self._needs_onboarding(session.session_state, user_id):
                final = self._attach_onboarding_video(final, session.session_state)
        else:
            needs_remediation = False
            if self.features.get("summarization", True):
                self._summarize_conversation(session, user_text, session.session_state)
            if self._interaction_assessment_enabled():
                needs_remediation = self._process_feedback(session, user_text, session.session_state)
            agent_input = self._build_agent_input(
                session, user_text, session.session_state, needs_remediation
            )
            # Cycle turns (the frustration turn + the turn evaluating the
            # remediation) and onboarding are never recorded as clean SFT
            # trajectories.
            assessment = session.interaction_assessment
            cycle_turn = needs_remediation or (
                assessment is not None and assessment.pending is not None
            )
            routed = self._run_single_agent(
                agent_input, images, audio, geo_files,
                session.session_state, user_id, record=not cycle_turn,
            )

                if gate_block is not None:
                    final = StepOutput(content=gate_block.response or "")
                    log_info("turn routed to gate refusal")
                elif guardrail_block is not None:
                    final = StepOutput(content=guardrail_block.response or "")
                    log_info(
                        "turn routed to guardrail refusal "
                        f"(removed={','.join(guardrail_block.removed) or 'unknown'})"
                    )
                elif await asyncio.to_thread(
                    self._needs_onboarding, session.session_state, user_id
                ):
                    log_info("turn routed to welcoming agent (onboarding)")
                    final = await maybe_await(
                        self._run_welcoming_agent(session, user_text, run_input)
                    )
                else:
                    needs_remediation = False
                    if self.features.get("summarization", True):
                        await maybe_await(
                            self._summarize_conversation(session, user_text, session.session_state)
                        )
                    if self._interaction_assessment_enabled():
                        needs_remediation = await maybe_await(
                            self._process_feedback(
                                session, user_text, session.session_state
                            )
                        )
                    log_debug(
                        f"turn routed to main agent remediation={needs_remediation} "
                        f"history={len(session.runs)}"
                    )
                    agent_input = self._build_agent_input(
                        session,
                        user_text,
                        session.session_state,
                        needs_remediation,
                        run_input=run_input,
                    )
                    # Cycle turns (the frustration turn + the turn evaluating the
                    # remediation) and onboarding are never recorded as clean SFT
                    # trajectories.
                    assessment = session.interaction_assessment
                    cycle_turn = needs_remediation or (
                        assessment is not None and assessment.pending is not None
                    )
                    routed = await maybe_await(
                        self._run_single_agent(
                            agent_input, run_input,
                            session.session_state, user_id, record=not cycle_turn,
                        )
                    )

                    # The plain new answer (before the apology) is what completes
                    # the DPO pair; store it now, apology generation may fail.
                    if (
                        assessment and assessment.pending and not assessment.pending.closed
                        and not assessment.pending.new_response
                    ):
                        assessment.pending.new_response = routed.content or (
                            "\n".join(
                                a.transcript for a in (routed.audio or []) if a.transcript
                            )
                        )

                    if needs_remediation:
                        routed = await maybe_await(self._generate_apology(routed))

                    final = routed

                final = await maybe_await(self._finalize_output(final, user_id))
                if self.gates.enabled:
                    final = self._run_output_gates(final, session, channel)
                # The input bundle is run-scoped; never persist it (or the raw pasted
                # GeoJSON) in the history/state.
                session.session_state.pop("geo_input_context", None)
                await asyncio.to_thread(self._persist_session, session, user_text, final)
                await asyncio.to_thread(self._finalize_pending_history, session)
                final.run_id = turn_id
                log_info(
                    f"turn done in {(perf_counter() - started) * 1000:.0f}ms "
                    f"content={len(final.content or '')}c "
                    f"media=img:{len(final.images or [])},aud:{len(final.audio or [])},"
                    f"file:{len(final.files or [])}"
                )
                return final
            except Exception:
                # The failing stage already logged its traceback; this summary
                # makes the failure attributable to this run.
                log_error(
                    f"turn failed after {(perf_counter() - started) * 1000:.0f}ms "
                    f"user={_short_id(user_id)} session={_short_id(session_id)}"
                )
                raise

    def _feature_flags(self) -> str:
        """Effective feature toggles for the turn-start log."""

            # users onboarded before this feature get the video once
            if (self.features.get("onboarding-video") or {}).get("send-to-existing"):
                routed = self._attach_onboarding_video(routed, session.session_state)

            final = routed
        def flag(key: str, default: bool = True) -> str:
            value = self.features.get(key, default)
            if hasattr(value, "enable"):
                value = value.enable
            elif isinstance(value, dict):
                value = value.get("enable", default)
            return "on" if value else "off"

        return (
            f"onboarding={flag('onboarding')} terms={flag('terms-acceptance', False)} "
            f"first_contact={flag('first-contact')} summarization={flag('summarization')} "
            f"assessment={flag('interaction-assessment')} guardrails={flag('guardrails')} "
            f"tts={flag('tts')}"
        )

    def get_session_state(self, user_id: Optional[str] = None, session_id: str = "") -> dict:
        """Load the persisted session state (used by the debug panel)."""
        if self.store is not None:
            loaded = self.store.get(user_id, session_id)
            if loaded is not None:
                return loaded.get("session_state", {})
        return {}

    async def aget_session_state(self, user_id: Optional[str] = None, session_id: str = "") -> dict:
        """Async version of :meth:`get_session_state` (DB in a thread)."""
        return await asyncio.to_thread(self.get_session_state, user_id=user_id, session_id=session_id)

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    @stage("load_session")
    def _load_session(
        self, user_id: str, session_id: str, session_state: Optional[dict]
    ) -> Session:
        """Load the (store-backed) session, or start a fresh one."""
        if self.store is not None:
            loaded = self.store.get(user_id, session_id)
            if loaded is not None:
                session = Session(
                    user_id=user_id,
                    session_id=session_id,
                    session_state=loaded.get("session_state", {}),
                    runs=loaded.get("runs", []),
                    interaction_assessment=loaded.get("interaction_assessment"),
                )
                log_debug(
                    f"session loaded runs={len(session.runs)} "
                    f"state_keys={len(session.session_state)}"
                )
                return session
        log_debug(
            "session new "
            f"store={'yes' if self.store is not None else 'no'} "
            f"state_keys={len(session_state or {})}"
        )
        return Session(
            user_id=user_id,
            session_id=session_id,
            session_state=session_state or {},
        )

    @stage("persist_session")
    def _persist_session(self, session: Session, user_input: Any, final: StepOutput) -> None:
        """Save the session state and append the run to the history."""
        if self.store is None:
            log_debug("session persist skipped (no store)")
            return
        user_text = user_input if isinstance(user_input, str) else str(user_input or "")
        session.runs.append({"user": user_text, "assistant": final.content or ""})
        self.store.save(
            session.user_id,
            session.session_id,
            session_state=session.session_state,
            runs=session.runs,
            interaction_assessment=session.interaction_assessment,
        )
        log_debug(
            f"session persisted runs={len(session.runs)} "
            f"state_keys={len(session.session_state)}"
        )

    # ------------------------------------------------------------------
    # Input pre-processing
    # ------------------------------------------------------------------

    @stage("input_preprocessing")
    async def _input_preprocessing(
        self,
        input: Any,
        images: Optional[list],
        audio: Optional[list],
        files: Optional[list],
        videos: Optional[list] = None,
    ) -> tuple[str, Input]:
        """Convert media to text and build the complete tool-facing Input.

        Returns:
            Tuple ``(user_text, run_input)`` — the consolidated text for the
            next stages, and the :class:`Input` bundle (text, media, files and
            the single :class:`GeoInput`) injected into every tool.

        Pasted GeoJSON is extracted before the guardrail stage, replaced by a
        ``<geo_input id="..."/>`` marker, and stored only in the run-scoped
        Input — never in the persisted history.

        The transcription and the description are redacted HERE, and not in
        the pipeline guardrail stage: the redacted text is what gets persisted
        in the run history, so redacting one stage later would leave a raw
        copy in the database. Typed text arrives already redacted at the
        channel doors (MessageContent __post_init__ in whatsapp/helpers;
        streamlit_webapp).
        """
        from semente.services.geospatial.geojson_io import (
            GEO_INPUT_PLACEHOLDER,
            extract_geojson_from_text,
        )
        from time import perf_counter

        parts: list[str] = []
        pasted_geojsons: list[dict] = []

        texto = _input_as_string(input)
        if texto:
            cleaned, pasted_geojsons = extract_geojson_from_text(texto)
            log_debug(
                f"text input {len(texto)}c pasted_geojson={len(pasted_geojsons)}"
            )
            if cleaned:
                parts.append(cleaned)

        if images:
            from semente.agents.media_agents import image_description_agent

            started = perf_counter()
            try:
                turn = await arun_agent(
                    image_description_agent, AgentInput(text="", images=images)
                )
                # Redacted HERE, not in the guardrail stage: the
                # transcription/description is what gets persisted in the run
                # history, which is stored. Redacting only in the next stage
                # would leave a raw copy in the database.
                description = self._run_media_guardrails(turn.content or "", "image")
                log_debug(
                    f"image description ok in {(perf_counter() - started) * 1000:.0f}ms "
                    f"images={len(images)} description={len(description)}c"
                )
                if description:
                    parts.append(f"[IMAGEM]{description}[/IMAGEM]")
            except Exception as e:
                log_error(
                    f"image description failed after "
                    f"{(perf_counter() - started) * 1000:.0f}ms "
                    f"images={len(images)} error={type(e).__name__}: {e}"
                )

        if audio:
            from semente.agents.media_agents import audio_transcription_agent

            started = perf_counter()
            try:
                turn = await arun_agent(
                    audio_transcription_agent, AgentInput(text="", audio=audio)
                )
                # Same reason as the image description: redact before persisting.
                transcription = self._run_media_guardrails(turn.content or "", "audio")
                log_debug(
                    f"audio transcription ok in {(perf_counter() - started) * 1000:.0f}ms "
                    f"clips={len(audio)} text={len(transcription)}c"
                )
                if transcription:
                    parts.append(transcription)
            except Exception as e:
                log_error(
                    f"audio transcription failed after "
                    f"{(perf_counter() - started) * 1000:.0f}ms "
                    f"clips={len(audio)} error={type(e).__name__}: {e}"
                )

        geo_candidates: list[GeoInput] = [
            GeoInput(id="geojson", geojson=obj, source="text")
            for obj in pasted_geojsons
        ]
        non_geo_files: list[File] = list(files or [])
        errors: list[str] = []

        if files:
            log_debug("Converting geo file to GeoJSON...")
            converted, errors, non_geo_files = await asyncio.to_thread(
                _convert_geo_files, files
            )
            geo_candidates.extend(converted)

        geo = geo_candidates[0] if geo_candidates else None
        if len(geo_candidates) > 1:
            errors.append(
                "Only one geospatial input per message is supported right now. "
                "The first geospatial input was used."
            )

        for error in errors:
            parts.append(
                f"[GEOSPATIAL FILE]The uploaded file could not be processed: "
                f"{error}[/GEOSPATIAL FILE]"
            )

        if geo is not None:
            marker = f'<geo_input id="{geo.id}"/>'
            replaced = False
            for index, part in enumerate(parts):
                if GEO_INPUT_PLACEHOLDER in part:
                    parts[index] = part.replace(GEO_INPUT_PLACEHOLDER, marker)
                    replaced = True
            if not replaced:
                # The GeoInput came from an uploaded file; make it visible in
                # the user text just like pasted GeoJSON.
                parts.append(marker)

        user_text = "\n".join(parts)
        run_input = Input(
            input=user_text,
            images=list(images or []),
            videos=list(videos or []),
            audios=list(audio or []),
            files=non_geo_files,
            geo=geo,
        )
        log_debug(
            f"input preprocessed text={len(user_text)}c "
            f"non_geo_files={len(non_geo_files)} "
            f"geo={geo.id + ':' + geo.source if geo is not None else 'none'} "
            f"errors={len(errors)}"
        )
        return user_text, run_input

    # ------------------------------------------------------------------
    # Guardrail chain
    # ------------------------------------------------------------------

    @stage("run_input_guardrails")
    def _run_input_guardrails(
        self, user_text: str, session: Session
    ) -> tuple[str, Optional[GuardrailResult]]:
        """Run the pluggable guardrail chain on the consolidated text.

        The user keeps the requests they made in the same message, and the
        datum never reaches the agent. Returns ``(text, blocked_result)``:
        when a guard blocks, ``text`` is the guarded text (kept for
        persistence) and ``blocked_result.response`` is the user-facing reply
        — the agent never runs that turn. Typed text is also redacted at the
        channel doors; this stage additionally covers what only became text
        inside this turn (audio transcription, image description).

        Logging: one ``INFO`` summary per turn — the turn outcome at a glance
        (guardrail count, clean/redacted/blocked); per-guard detail goes to
        ``DEBUG`` (visible with ``APP_ENV=development``).
        """
        if not self._chain:
            log_debug("guardrails[pipeline]: feature off or no guards declared")
            return user_text, None

        log_debug(
            f"guardrails[pipeline]: running {len(self._chain.guardrails)} guard(s) "
            f"on {len(user_text)} char(s)"
        )
        result = self._chain.redact(
            GuardrailContext(
                text=str(user_text),
                session_state=session.session_state,
                user_id=session.user_id,
                source="pipeline",
            )
        )
        if result.blocked:
            log_info(
                f"guardrails[pipeline]: BLOCKED by ({', '.join(result.removed) or 'unknown'}) "
                "— agent skipped, refusal reply sent"
            )
            return result.text, result
        if result.removed:
            # Only the types, never the values.
            log_info(f"guardrails[pipeline]: removed ({', '.join(result.removed)})")
        else:
            log_info(f"guardrails[pipeline]: {len(self._chain.guardrails)} guard(s) ran — clean")
        return result.text, None

    # ------------------------------------------------------------------
    # Gate chain
    # ------------------------------------------------------------------

    @stage("run_input_gates")
    def _run_input_gates(
        self, user_text: str, session: Session, channel: Optional[str]
    ) -> GateResult:
        """Run the INPUT gates before guardrails; return the chain decision."""
        result = self.gates.run(
            GatePhase.INPUT,
            user_text,
            session_state=session.session_state,
            user_id=session.user_id,
            channel=channel,
        )
        if result.blocked:
            log_info("gates[input]: blocked the turn — agent skipped")
        elif result.text != user_text:
            log_info(f"gates[input]: rewrote text ({len(user_text)}c -> {len(result.text)}c)")
        else:
            log_info(f"gates[input]: {len(self.gates.gates)} gate(s) ran — clean")
        return result

    @stage("run_output_gates")
    def _run_output_gates(
        self, response: StepOutput, session: Session, channel: Optional[str]
    ) -> StepOutput:
        """Run the OUTPUT gates on the assembled reply, before persistence."""
        original = response.content or ""
        result = self.gates.run(
            GatePhase.OUTPUT,
            original,
            session_state=session.session_state,
            user_id=session.user_id,
            channel=channel,
        )
        if result.blocked:
            response.content = result.response or ""
            response.images = []
            response.videos = []
            response.audio = []
            response.files = []
            log_info("gates[output]: blocked the reply — media cleared")
            return response
        if result.text != original:
            response.content = result.text
            # The audio was synthesized from the un-gated text; do not deliver it.
            if response.audio:
                log_warning("gates[output]: text rewritten — generated audio cleared")
                response.audio = []
            log_info(f"gates[output]: rewrote reply ({len(original)}c -> {len(result.text)}c)")
        else:
            log_info(f"gates[output]: {len(self.gates.gates)} gate(s) ran — clean")
        return response

    def _run_media_guardrails(self, text: str, label: str) -> str:
        """Guardrail redaction on media-derived text (transcription/description).

        Blocking cannot happen here by design: the media text joins other
        input parts and a whole-turn refusal is decided at the pipeline
        stage — here a ``blocked`` guard is logged and its (redacted) text is
        still used, so the raw value is never persisted.
        """
        chain = self._chain
        if chain is None:
            return text
        result = chain.redact(GuardrailContext(text=text, source="media"))
        if result.blocked:
            log_info(
                "guardrails[media]: a guard reported a block for media-derived "
                f"text (label={label}) — media cannot block the turn; keeping "
                "the redacted text"
            )
        elif result.removed:
            log_info(f"guardrails[media:{label}]: removed ({', '.join(result.removed)})")
        return result.text

    def _sanitize(self, data):
        """Sanitize persisted JSON-like data through the active chain."""
        if self._chain is None:
            return data
        after = self._chain.sanitize_json(data)
        try:
            if json.dumps(data, default=str) != json.dumps(after, default=str):
                log_debug("guardrails[persistence]: sensitive spans redacted before persistence")
        except TypeError:
            pass
        return after

    # ------------------------------------------------------------------
    # Onboarding gate
    # ------------------------------------------------------------------

    def _onboarding_enabled(self) -> bool:
        """The ``features.onboarding`` switch (absent means on)."""
        value = self.features.get("onboarding", True)
        if isinstance(value, dict):
            return bool(value.get("enable", True))
        return bool(value)

    def _terms_enabled(self) -> bool:
        """The ``features.terms-acceptance`` gate (absent means off).

        Accepts a bare boolean, a dict, or the normalized ``TermsConfig`` so
        the harness works with programmatically built manifests too.
        """
        value = self.features.get("terms-acceptance")
        if value is None:
            return False
        if hasattr(value, "enable"):
            return bool(value.enable)
        if isinstance(value, dict):
            return bool(value.get("enable", False))
        return bool(value)

    def _first_contact_enabled(self) -> bool:
        """The ``features.first-contact`` gate (absent means on).

        On: the first contact is a greeting plus the name/role persona
        meeting. Off: no greeting and no persona meeting — the persona system
        keeps working, but name/role are never asked during onboarding. The
        terms stage, when enabled, still greets while asking for consent.
        Accepts a bare boolean, a dict, or anything carrying an ``enable``
        attribute.
        """
        value = self.features.get("first-contact", True)
        if hasattr(value, "enable"):
            return bool(value.enable)
        if isinstance(value, dict):
            return bool(value.get("enable", True))
        return bool(value)

    @stage("needs_onboarding")
    def _needs_onboarding(self, state: dict, user_id: Optional[str]) -> bool:
        """Return True if the user still needs to go through onboarding.

        Onboarding covers the formal acceptance of the terms (only when
        ``features.terms-acceptance`` is enabled) and, when
        ``features.first-contact`` is on, the identification profile (name +
        role). Both are resolved from ``session_state`` when present and only
        looked up in the database for the parts still missing, so a user who
        already completed them is never asked again — not even in a brand new
        session. On the way out, the stored profile is copied into
        ``session_state`` so the agent can personalise from the first reply.

        ``features.first-contact: false`` disables the greeting and the
        persona meeting. Only the terms stage (when enabled) still needs the
        welcoming agent; its prompt greets the user while asking for consent.

        When neither the terms nor the first contact is enabled there is
        nothing for the welcoming agent to do, so the gate returns False
        immediately and the main agent handles every turn.

        ``features.onboarding: false`` turns the whole gate off (terms and
        profile): every turn goes straight to the main agent — meant for
        anonymous, single-purpose apps such as a docs or FAQ bot. The
        session-state bootstrap below still runs.

        The completeness rule (``is_persona_complete``) is shared with the
        welcoming agent, so the gate and the agent can never disagree on
        whether the user's identification is done.
        """
        from semente.database.models import UserProfile, UserTermsAcceptance
        from semente.database.session import SessionLocal

        migrated_state = migrate_session_state(state)
        state.clear()
        state.update(migrated_state)

        if state.get("workflow_state") is None:
            state["workflow_state"] = WorkflowState().model_dump()

        if not self._onboarding_enabled():
            log_debug("onboarding gate: onboarding feature off → main agent")
            return False

        terms_enabled = self._terms_enabled()
        first_contact_enabled = self._first_contact_enabled()

        # Nothing to onboard: no terms to accept and no first contact
        # (greeting + persona meeting). Never call the welcoming agent.
        if not terms_enabled and not first_contact_enabled:
            log_debug("onboarding gate: terms and first contact off → main agent")
            return False

        terms_accepted = bool(state.get("terms_accepted")) or not terms_enabled
        persona = state.get("user_persona") or {}

        # First-contact off: terms only (the both-off case returned above).
        # No persona gate, no greeting and no profile lookup.
        if not first_contact_enabled:
            if terms_accepted:
                log_debug(
                    "onboarding gate: terms accepted (first contact off) → main agent"
                )
                return False

            user_id = user_id or state.get("user_id")
            if not user_id:
                log_debug("onboarding gate: terms pending, no user id → welcoming agent")
                return True

            db_session = SessionLocal()
            try:
                acceptance = db_session.query(UserTermsAcceptance).filter(
                    UserTermsAcceptance.user_id == user_id,
                    UserTermsAcceptance.accepted == True,  # noqa: E712
                ).first()
            finally:
                db_session.close()

            if not acceptance:
                log_debug(
                    f"onboarding gate: user={_short_id(user_id)} terms not accepted "
                    "(db) → welcoming agent"
                )
                return True

            state["terms_accepted"] = True
            log_debug("onboarding gate: terms accepted (db) → main agent")
            return False

        if terms_accepted and is_persona_complete(persona):
            log_debug("onboarding gate: terms accepted + persona complete → main agent")
            return False

        user_id = user_id or state.get("user_id")
        if not user_id:
            log_debug("onboarding gate: no user id → welcoming agent")
            return True

        db_session = SessionLocal()
        try:
            if terms_enabled and not terms_accepted:
                acceptance = db_session.query(UserTermsAcceptance).filter(
                    UserTermsAcceptance.user_id == user_id,
                    UserTermsAcceptance.accepted == True,  # noqa: E712
                ).first()

                if not acceptance:
                    log_debug(
                        f"onboarding gate: user={_short_id(user_id)} terms pending "
                        "(db) → welcoming agent"
                    )
                    return True

                state["terms_accepted"] = True

            if not is_persona_complete(persona):
                profile = db_session.query(UserProfile).filter(
                    UserProfile.user_id == user_id
                ).first()

                if profile is None:
                    log_debug(
                        f"onboarding gate: user={_short_id(user_id)} no profile (db) "
                        "→ welcoming agent"
                    )
                    return True

                # Fill only the fields still missing (or still holding the
                # schema sentinel), preserving values the agent just wrote
                # this session.
                for field in ("name", "role"):
                    if not is_persona_field_informed(persona.get(field)) and getattr(profile, field):
                        persona[field] = getattr(profile, field)

                state["user_persona"] = persona

            needs = not is_persona_complete(state.get("user_persona") or {})
            log_debug(
                f"onboarding gate: needs={needs} terms_accepted={state.get('terms_accepted', terms_accepted)} "
                f"persona_complete={not needs}"
            )
            return needs
        finally:
            db_session.close()

    # ------------------------------------------------------------------
    # Agent stages
    # ------------------------------------------------------------------

    @stage("run_welcoming_agent")
    async def _run_welcoming_agent(
        self,
        session: Session,
        user_text: str,
        run_input: Input,
    ) -> StepOutput:
        """Run the staged welcoming agent (terms or persona stage).

        Onboarding turns (terms acceptance, persona setup) are SFT noise:
        they are never recorded into ``recent_agent_runs``.
        """
        state = session.session_state
        log_debug(
            f"welcoming agent={getattr(self.welcoming_agent, 'name', 'welcoming')} "
            f"terms_accepted={bool(state.get('terms_accepted'))} "
            f"persona_complete={is_persona_complete(state.get('user_persona') or {})}"
        )
        return await self._invoke_agent(
            self.welcoming_agent,
            self._build_agent_input(
                session, user_text, session.session_state, run_input=run_input
            ),
            run_input,
            session.session_state,
            session.user_id,
            record=False,
        )

    def _attach_onboarding_video(self, output: StepOutput, state: dict) -> StepOutput:
        """Attach the onboarding tutorial video once per user.

        Driven by ``features.onboarding-video.file`` (relative to the app
        root). A missing file only logs a warning: onboarding never breaks
        because of the video.
        """
        cfg = self.features.get("onboarding-video")
        if not cfg or state.get("onboarding_video_sent"):
            return output

        path = Path(cfg["file"])
        if not path.is_absolute():
            path = Path(self.base_dir) / path
        if not path.is_file():
            log_warning(f"onboarding-video: file not found ({path})")
            return output

        video = Video(content=path.read_bytes(), mime_type="video/mp4")
        output.videos = (output.videos or []) + [video]
        state["onboarding_video_sent"] = True
        return output

    @stage("summarize_conversation")
    async def _summarize_conversation(
        self, session: Session, user_text: str, state: dict
    ) -> None:
        """Maintain the rolling conversation summary in session state.

        Runs only every ``SUMMARY_THRESHOLD`` turns to avoid recomputing
        each time. Exposes the summary under ``state['conversation_summary']``
        so the agent's dynamic instructions can read it.
        """
        from semente.agents.summary_agent import summary_agent

        summary_state = InputManager.model_validate(state.get("summary_state", {}))

        if summary_state.runs_count < SUMMARY_THRESHOLD:
            summary_state.runs_count += 1
            state["summary_state"] = summary_state.model_dump()
            state["conversation_summary"] = summary_state.summary or ""
            log_debug(f"_summarize_conversation: skipping (runs_count={summary_state.runs_count})")
            return

        history_msgs = session.get_history(num_runs=SUMMARY_THRESHOLD)
        if not history_msgs:
            log_debug("_summarize_conversation: no history available, skipping")
            summary_state.runs_count += 1
            state["summary_state"] = summary_state.model_dump()
            state["conversation_summary"] = summary_state.summary or ""
            return

        recent_msgs = history_msgs[:HISTORY_WINDOW]

        summary_input = ""
        for idx, msg in enumerate(recent_msgs):
            request_msg, response_msg = msg
            summary_input += (
                f"[Iteration {idx}]\n"
                f"User: {request_msg}\n"
                f"Assistant: {response_msg}\n\n"
            )

        if user_text:
            summary_input += f"[Last Iteration]\nUser: {user_text}\n"

        try:
            turn = await arun_agent(
                summary_agent, AgentInput(text=summary_input, session_state=state)
            )
        except Exception as exc:
            log_error(f"_summarize_conversation: agent failed: {exc}", exc_info=True)
            summary_state.runs_count += 1
            state["summary_state"] = summary_state.model_dump()
            state["conversation_summary"] = summary_state.summary or ""
            return

        if turn and turn.content:
            summary_state.summary = turn.content
            summary_state.runs_count = 2
            log_info(
                f"summary updated runs_count={summary_state.runs_count} "
                f"chars={len(turn.content)} history={len(history_msgs)}"
            )
        else:
            log_debug("_summarize_conversation: agent returned empty content")
            summary_state.runs_count += 1

        state["summary_state"] = summary_state.model_dump()
        # Expose the running summary under a stable key so the agent's
        # dynamic instructions can read it (wrapped in <conversation_summary>
        # tags).
        state["conversation_summary"] = summary_state.summary or ""

    def _interaction_assessment_enabled(self) -> bool:
        """The interaction-assessment gate: bool or {enable, window_size}."""
        value = self.features.get("interaction-assessment", True)
        if hasattr(value, "enable"):
            return value.enable
        if isinstance(value, dict):
            return value.get("enable", True)
        return bool(value)

    @stage("process_feedback")
    async def _process_feedback(
        self, session: Session, user_text: str, state: dict
    ) -> bool:
        """Run the feedback loop: satisfaction, persistence, persona.

        Mirrors the old feedback sub-workflow: evaluate the satisfaction,
        route to the matching persistence branch, then conditionally update
        the user persona. Everything mutates the session's assessment.

        Returns True when a remediation cycle needs to run this turn (the
        user is frustrated **and** did not change the topic) — the caller
        then injects the retry instruction and runs the apology step.
        """
        await self._evaluate_satisfaction(session, user_text)
        needs_remediation = await asyncio.to_thread(self._persist_feedback, session)
        await self._manage_persona(session, user_text, state)
        return needs_remediation

    @stage("evaluate_satisfaction")
    async def _evaluate_satisfaction(
        self, session: Session, user_text: str
    ) -> None:
        """Run the satisfaction agent and store the result on the session.

        The result also carries the topic check (``changed_topic``): it
        decides whether a frustration opens a remediation cycle. The open
        DPO pair (``pending``) is carried over from the previous
        assessment — this turn's message may be its evaluation.
        """
        from semente.agents.feedback_agent import satisfaction_evaluation_agent
        from semente.schemas.interaction_assessment import Effectiveness

        history_data = session.get_history(num_runs=1)
        prior = session.interaction_assessment
        pending = prior.pending if prior else None
        # A closed pending is a leftover awaiting only the history
        # finalizer — it is never an evaluation turn, but it must be
        # carried so the finalizer can retry writing the row's history.
        has_pending = pending is not None and not pending.closed

        log_debug(
            f"satisfaction eval history={len(history_data)} pending={has_pending} "
            f"text={len(user_text)}c"
        )

        effectiveness: Optional[Effectiveness] = None

        try:
            evaluator_msg = ""
            if history_data:
                last_user_msg, last_workflow_response = history_data[0]
                evaluator_msg += "### Last Interaction ###\n"
                evaluator_msg += f"Last user message: {last_user_msg}\n\n"
                evaluator_msg += f"Last workflow response: {last_workflow_response}\n\n"
            evaluator_msg += f"Current user message: {user_text}\n"

            turn = await arun_agent(
                satisfaction_evaluation_agent,
                AgentInput(
                    text=evaluator_msg,
                    session_state={"pending_feedback": has_pending},
                ),
            )
            if turn and turn.structured:
                effectiveness = turn.structured
                if isinstance(effectiveness, dict):
                    effectiveness = Effectiveness.model_validate(effectiveness)
        except Exception as e:
            log_error(
                f"_evaluate_satisfaction: agent failed: {type(e).__name__}: {e}",
                exc_info=True,
            )

        if effectiveness is None:
            log_debug("_evaluate_satisfaction: no effectiveness result, using default")
            effectiveness = Effectiveness.model_validate(_DEFAULT_SATISFACTION)

        log_info(
            f"satisfaction level={effectiveness.level} "
            f"changed_topic={effectiveness.changed_topic} pending={has_pending}"
        )
        session.interaction_assessment = InteractionAssessment(
            satisfaction=effectiveness,
            pending=pending,
        )

    @stage("persist_feedback")
    def _persist_feedback(self, session: Session) -> bool:
        """Persist the interaction per the satisfaction level (DPO two-phase).

        The DPO pair is captured across two turns:

        - Turn n (level <= 2): insert a NegativeFeedback row right away with
          the rejected half (``prompt`` + ``rejected``; ``chosen`` empty),
          where the pair comes from the last history run (the exchange that
          generated the frustration). ``assessment.pending`` carries the
          record id so the row can be completed later; ``run()`` fills
          ``new_response`` after the agent runs. Also returned: True when a
          remediation cycle is open (frustration and the user did not change
          topic).
        - Turn n + 1: if ``assessment.pending`` exists (and is not closed),
          this turn is the user's evaluation of the new answer. Positive
          (level >= 4) completes the stored row with ``chosen`` and
          ``approved: true``; negative (level <= 2) marks the row as a failed
          remediation — ``approved: false`` plus the rejected new answer
          (``rejected_new``) — kept for manual analysis, not for training.
          Neutral leaves the row untouched. Either way the pending is marked
          closed: :meth:`_finalize_pending_history` (called after the run is
          appended to ``session.runs``) writes the cycle's ``history`` onto
          the row and drops the pending. NO new cycle opens this turn — if
          the user remains frustrated, a fresh cycle opens on the following
          turn.

        The SFT branch (positive satisfaction -> PositiveFeedback with the
        history of the recent clean runs) only sees clean, non-cycle turns:
        cycle turns and onboarding are never recorded into
        ``recent_agent_runs``.
        """
        import datetime
        from semente.database.models import NegativeFeedback, PositiveFeedback
        from semente.database.session import SessionLocal, engine

        # The harness owns feedback-table creation (the old tools did it via
        # create_all before they were removed).
        NegativeFeedback.metadata.create_all(bind=engine)

        state = session.session_state
        assessment = session.interaction_assessment
        if assessment is None:
            log_debug("feedback persist skipped (no interaction assessment)")
            return False
        satisfaction = assessment.satisfaction
        satisfaction_level = satisfaction.level
        changed_topic = satisfaction.changed_topic
        log_debug(
            f"feedback persist level={satisfaction_level} changed_topic={changed_topic} "
            f"recent_runs={len(state.get('recent_agent_runs', []))}"
        )

        recent_runs = state.get("recent_agent_runs", [])

        db_session = SessionLocal()
        try:
            # A pending pair that is not closed makes this turn the
            # evaluation turn: consume it and never open a new cycle on
            # the same turn. The row gains the evaluation outcome:
            # ``approved: True`` with the new answer as ``chosen``
            # (positive evaluation -> completed DPO pair), or
            # ``approved: False`` plus ``rejected_new`` (failed
            # remediation -> kept for manual analysis, not for training).
            # The pending is marked closed (not dropped): the history
            # finalizer still needs its record_id + cycle_start to write
            # the cycle's history.
            pending = assessment.pending
            if pending is not None and pending.closed:
                # Leftover from a failed finalization — not an eval turn.
                pending = None
            evaluation_turn = pending is not None
            if pending:
                if satisfaction_level >= 4 and pending.new_response:
                    record = db_session.get(NegativeFeedback, pending.record_id)
                    if record is not None:
                        record.chosen = self._sanitize(pending.new_response)
                        record.approved = True
                        db_session.commit()
                        log_info(
                            f"feedback dpo approved record={pending.record_id} "
                            f"level={satisfaction_level}"
                        )
                elif satisfaction_level <= 2 and pending.new_response:
                    # Failed remediation: useless for training (no chosen)
                    # but valuable for manual analysis of repeated issues.
                    record = db_session.get(NegativeFeedback, pending.record_id)
                    if record is not None:
                        record.rejected_new = self._sanitize(pending.new_response)
                        record.approved = False
                        db_session.commit()
                        log_info(
                            f"feedback dpo failed-remediation record={pending.record_id} "
                            f"level={satisfaction_level} (kept for analysis)"
                        )
                pending.closed = True
                log_debug(
                    f"feedback pending closed record={pending.record_id} "
                    f"cycle_start={pending.cycle_start}"
                )

            if satisfaction_level >= 4 and recent_runs:
                sanitized_history = self._sanitize(recent_runs)
                feedback_record = PositiveFeedback(
                    timestamp=datetime.datetime.utcnow().isoformat(),
                    history=sanitized_history,
                    grade=satisfaction_level,
                )
                db_session.add(feedback_record)
                db_session.commit()
                log_info(
                    f"feedback sft recorded id={feedback_record.id} "
                    f"runs={len(recent_runs)} level={satisfaction_level}"
                )

            if satisfaction_level <= 2 and not evaluation_turn:
                history = session.get_history(num_runs=1)
                if history:
                    prompt, rejected = history[0]
                    feedback_record = NegativeFeedback(
                        timestamp=datetime.datetime.utcnow().isoformat(),
                        prompt=self._sanitize(prompt),
                        rejected=self._sanitize(rejected),
                        chosen="",
                    )
                    db_session.add(feedback_record)
                    db_session.commit()
                    # Everything about the interaction assessment stays in
                    # one object: the pending pair rides the assessment
                    # (persisted on its own DB column), not session_state.
                    assessment.pending = PendingFeedback(
                        record_id=feedback_record.id,
                        # The frustration run itself will be appended by
                        # _persist_session right after this turn — the
                        # cycle's history starts exactly there.
                        cycle_start=len(session.runs),
                    )
                    log_info(
                        f"feedback negative registered record={feedback_record.id} "
                        f"level={satisfaction_level} cycle_start={len(session.runs)}"
                    )

        except Exception as e:
            log_error(f"_persist_feedback failed: {type(e).__name__}: {e}", exc_info=True)
            db_session.rollback()
            return False
        finally:
            db_session.close()

        log_debug(
            f"feedback persist done evaluation_turn={evaluation_turn} "
            f"remediate={satisfaction_level <= 2 and not changed_topic and not evaluation_turn}"
        )
        return (
            satisfaction_level <= 2 and not changed_topic and not evaluation_turn
        )

    @stage("finalize_pending_history")
    def _finalize_pending_history(self, session: Session) -> None:
        """Write the frustration cycle's ``history`` onto the stored row.

        Called after ``_persist_session`` so the evaluation run is already
        in ``session.runs``: the history is the (up to 3) ``{user,
        assistant}`` runs from ``pending.cycle_start`` (the moment the
        system noticed the frustration) onward. On success (or when there
        is nothing to write) the pending is dropped; on failure it stays
        closed so a later turn can retry.
        """
        assessment = session.interaction_assessment
        if assessment is None or assessment.pending is None:
            return
        pending = assessment.pending
        if not pending.closed:
            log_debug(
                f"pending history deferred record={pending.record_id} "
                "(pending still open)"
            )
            return

        from semente.database.models import NegativeFeedback
        from semente.database.session import SessionLocal, engine

        NegativeFeedback.metadata.create_all(bind=engine)

        history = [
            {"user": run.get("user", ""), "assistant": run.get("assistant", "")}
            for run in session.runs[pending.cycle_start:][:3]
        ]

        db_session = SessionLocal()
        try:
            if history:
                record = db_session.get(NegativeFeedback, pending.record_id)
                if record is not None:
                    record.history = self._sanitize(history)
                    db_session.commit()
                    log_info(
                        f"feedback cycle history written record={pending.record_id} "
                        f"runs={len(history)}"
                    )
            assessment.pending = None
        except Exception as e:
            log_error(
                f"_finalize_pending_history failed: {type(e).__name__}: {e}",
                exc_info=True,
            )
            db_session.rollback()  # pending stays closed for a retry
        finally:
            db_session.close()

    @stage("manage_persona")
    async def _manage_persona(self, session: Session, user_text: str, state: dict) -> None:
        """Conditionally run the persona manager agent and apply updates.

        Runs the persona manager only when the user is not frustrated
        (satisfaction >= 3). The assessment is NOT cleared here: it is
        replaced wholesale by ``_evaluate_satisfaction`` on the next turn,
        and its ``pending`` DPO pair must survive until it is consumed by
        ``_persist_feedback`` on the evaluation turn. Name and role never
        change here: they are declared identity (onboarding tools only) —
        deduction does not overwrite declaration.
        """
        from semente.agents.persona_agent import persona_manager_agent
        from semente.schemas.user_persona import (
            CommunicationPreference,
            PersonaUpdate,
            UserPersona,
        )

        assessment = session.interaction_assessment
        if assessment is None:
            log_debug("persona manage skipped (no interaction assessment)")
            return

        # A malformed assessment would break every subsequent comparison.
        # Drop it and move on.
        if not isinstance(assessment, InteractionAssessment):
            try:
                assessment = InteractionAssessment.model_validate(assessment)
                session.interaction_assessment = assessment
            except Exception as e:
                log_error(
                    f"_manage_persona: invalid assessment discarded: "
                    f"{type(e).__name__}: {e}",
                    exc_info=True,
                )
                session.interaction_assessment = None
                return

        if assessment.satisfaction.level < 3:
            log_debug(
                f"persona manage skipped (satisfaction={assessment.satisfaction.level})"
            )
            return

        try:
            if assessment.satisfaction.level >= 3:
                turn = await arun_agent(
                    persona_manager_agent,
                    AgentInput(
                        text=user_text,
                        session_state={"interaction_assessment": assessment.model_dump()},
                    ),
                )
                if turn and turn.structured:
                    # Parse the PersonaUpdate from the agent's response
                    persona_update = turn.structured
                    if isinstance(persona_update, dict):
                        persona_update = PersonaUpdate.model_validate(persona_update)

                    # Apply updates to state["user_persona"]
                    current_persona = state.get("user_persona", {})
                    user_persona = (
                        UserPersona.model_validate(current_persona)
                        if current_persona
                        else UserPersona()
                    )

                    # Apply scalar field updates (only if non-None)
                    if persona_update.regionality is not None:
                        user_persona.regionality = persona_update.regionality

                    # Apply preference updates (add new, update existing)
                    existing_prefs = {
                        p.key: i for i, p in enumerate(user_persona.communication_preferences)
                    }
                    for new_pref in persona_update.communication_preferences:
                        normalized_key = new_pref.key.strip().lower()
                        if normalized_key in existing_prefs:
                            idx = existing_prefs[normalized_key]
                            user_persona.communication_preferences[idx] = CommunicationPreference(
                                key=normalized_key,
                                description=new_pref.description,
                            )
                        else:
                            user_persona.communication_preferences.append(
                                CommunicationPreference(
                                    key=normalized_key,
                                    description=new_pref.description,
                                )
                            )
                            existing_prefs[normalized_key] = len(
                                user_persona.communication_preferences
                            ) - 1

                    state["user_persona"] = user_persona.model_dump()
                    log_debug(
                        f"persona updated regionality={user_persona.regionality is not None} "
                        f"preferences={len(user_persona.communication_preferences)}"
                    )

        except Exception as e:
            log_error(
                f"_manage_persona: agent failed: {type(e).__name__}: {e}",
                exc_info=True,
            )

    @stage("build_agent_input")
    def _build_agent_input(
        self,
        session: Session,
        user_text: str,
        state: dict,
        remediate: bool = False,
        run_input: Input | None = None,
    ) -> str:
        """Assemble the input string for the single agent (or welcoming agent).

        Wraps the consolidated user text in ``<input>`` tags and stashes the
        dynamic conversation-history block in ``state['history_context']`` so
        the agent's dynamic instructions can read it. The history grows and
        shrinks via ``InputManager.runs_count``. When ``remediate`` is set
        (frustration detected and the user did not change the topic), a
        ``<feedback_instruction>`` block is appended: the agent must generate
        a better answer without apologizing, or move on to the next topic.
        ``run_input`` announces the current GeoInput through
        ``state['geo_input_context']``.
        """
        input_manager = InputManager.model_validate(state.get("summary_state", {}))

        history_msgs = session.get_history(num_runs=input_manager.runs_count)

        history_block = ""
        if history_msgs:
            history_block = "<iterations>"
            for idx, msg in enumerate(history_msgs):
                user_msg, assistant_msg = msg
                history_block += (
                    f"\n[Iteration {idx}]\n"
                    f"User: {user_msg}\n"
                    f"Assistant: {assistant_msg}\n"
                )
            history_block += "</iterations>"

        state["history_context"] = history_block
        state["geo_input_context"] = _geo_input_context(
            run_input.geo if run_input is not None else None
        )

        parts: list[str] = []
        if user_text:
            parts.append(f"<input>\n{user_text}\n</input>")

        if remediate:
            parts.append(_REMEDIATION_INSTRUCTION)

        agent_input = "\n".join(parts)
        log_debug(
            f"agent input history_runs={len(history_msgs)} "
            f"history_chars={len(history_block)} remediate={remediate} "
            f"geo={'yes' if state.get('geo_input_context') else 'no'} "
            f"total={len(agent_input)}c"
        )
        return agent_input

    @staticmethod
    def _raw_user_text(text: str) -> str:
        """Extract the raw user message from the decorated agent input.

        The agent input wraps the user text in ``<input>`` tags and may
        append a ``<feedback_instruction>`` block. SFT trajectories must
        store only what the user actually said, so the wrappers are stripped
        (falling back to tag removal when the extraction fails).
        """
        start = text.find("<input>")
        if start != -1:
            start += len("<input>")
            end = text.find("</input>", start)
            if end != -1 and text[start:end].strip():
                return text[start:end].strip()
        raw = text.split("<feedback_instruction>")[0]
        return raw.replace("<input>", "").replace("</input>", "").strip()

    @stage("run_single_agent")
    async def _run_single_agent(
        self,
        agent_input: str,
        run_input: Input,
        state: dict,
        user_id: str,
        record: bool = True,
    ) -> StepOutput:
        """Run the single agent with the enriched input and full run Input."""
        if run_input.geo is not None:
            log_debug(
                f"forwarding GeoInput '{run_input.geo.id}' to "
                f"{getattr(self.agent, 'name', 'agent')}"
            )

        return await self._invoke_agent(
            self.agent,
            agent_input,
            run_input,
            state,
            user_id,
            record=record,
        )

    @stage("invoke_agent")
    async def _invoke_agent(
        self,
        agent: Any,
        text: str,
        run_input: Input,
        state: dict,
        user_id: str,
        record: bool = True,
    ) -> StepOutput:
        """Run one backend agent and wrap the turn as a :class:`StepOutput`.

        On agent failure, logs the error and returns a friendly message —
        the channel always has something to deliver to the user. When
        ``record`` is set, the turn is appended to
        ``state['recent_agent_runs']`` (the SFT trajectory source): onboarding
        and remediation-cycle turns pass ``record=False`` so they never
        pollute the clean-turn history.
        """
        agent_name = getattr(agent, "name", "agent")
        model = getattr(agent, "model", "default")
        log_debug(
            f"invoke agent={agent_name} model={model} input={len(text)}c "
            f"record={record} "
            f"media=img:{len(run_input.images or [])},aud:{len(run_input.audios or [])},"
            f"file:{len(run_input.files or [])}"
        )
        try:
            turn = await arun_agent(
                agent,
                AgentInput(
                    text=text,
                    images=run_input.images or None,
                    audio=run_input.audios or None,
                    files=run_input.files or None,
                    run_input=run_input,
                    session_state=state,
                    user_id=user_id,
                ),
            )

            feedback_config = self.features.get("interaction-assessment", {})
            is_enabled = False
            window_size = 5

            if hasattr(feedback_config, "enable"):
                is_enabled = feedback_config.enable
                window_size = getattr(feedback_config, "window_size", 5)
            elif isinstance(feedback_config, dict):
                is_enabled = feedback_config.get("enable", True)
                window_size = feedback_config.get("window_size", 5)

            if is_enabled and record:
                turn_record = {
                    # Store the RAW user text: the decorated ``text`` carries
                    # XML wrappers (<input>, <feedback_instruction>) that are
                    # meaningless for training data.
                    "user": self._raw_user_text(text),
                    "assistant": turn.content or "",
                    "tools": [],
                    "messages": []
                }

                if hasattr(turn, "tools") and turn.tools:
                    for tool in turn.tools:
                        turn_record["tools"].append({
                            "tool_name": getattr(tool, "tool_name", "unknown"),
                            "tool_args": getattr(tool, "tool_args", {}),
                            "result": getattr(tool, "result", None)
                        })

                if hasattr(turn, "messages") and turn.messages:
                    for msg in turn.messages:
                        msg_dict = {
                            "role": getattr(msg, "role", "unknown"),
                            "content": getattr(msg, "content", None)
                        }
                        if hasattr(msg, "tool_calls") and msg.tool_calls:
                            msg_dict["tool_calls"] = msg.tool_calls
                        turn_record["messages"].append(msg_dict)

                recent_runs = state.get("recent_agent_runs", [])
                recent_runs.append(turn_record)

                if len(recent_runs) > window_size:
                    recent_runs = recent_runs[-window_size:]

                state["recent_agent_runs"] = recent_runs
                    log_debug(
                        f"recent_agent_runs window trimmed to {window_size}"
                    )

                state["recent_agent_runs"] = recent_runs
                log_debug(
                    f"agent turn recorded runs={len(recent_runs)} "
                    f"window={window_size}"
                )
            elif not record:
                log_debug("agent turn not recorded (onboarding or feedback cycle)")

        except Exception as exc:
            # The backend adapter logged the traceback; this adds the agent and
            # input context and keeps the user-facing fallback.
            log_error(
                f"agent={agent_name} model={model} failed: "
                f"{type(exc).__name__}: {exc} input={len(text)}c"
            )
            return StepOutput(
                content="Sorry, there was an error during execution. Please try again later!"
            )

        log_debug(
            f"invoke done agent={agent_name} content={len(turn.content or '')}c "
            f"media=img:{len(getattr(turn, 'images', None) or [])},"
            f"aud:{len(getattr(turn, 'audio', None) or [])},"
            f"file:{len(getattr(turn, 'files', None) or [])}"
        )
        return StepOutput(
            content=turn.content or "",
            images=turn.images,
            videos=turn.videos,
            audio=turn.audio,
            files=turn.files,
            metrics=turn.metrics,
        )
        
    @stage("generate_apology")
    async def _generate_apology(self, routed: StepOutput) -> StepOutput:
        """Wrap the new answer with an apology + evaluation request.

        Runs the remediation agent on the plain new answer. The agent's
        output has three parts separated by ``[PAUSE]``: the apology, the
        answer (echoed unchanged), and the evaluation call-to-action. The
        final message keeps the fixed order: FIRST the apology, THEN the
        new answer, THEN the evaluation request at the end.

        On failure the main answer is still delivered unchanged.
        """
        from semente.agents.feedback_agent import remediation_agent
        from semente.tools.types import Audio

        base = routed.content or ""
        if not base and routed.audio:
            base = "\n".join(a.transcript for a in routed.audio if a.transcript)
        if not base:
            log_debug("apology skipped (empty answer)")
            return routed

        try:
            turn = await arun_agent(remediation_agent, AgentInput(text=base))
            raw = (turn.content or "").split("[PAUSE]")
            apology = raw[0].strip()
            evaluation = raw[2].strip() if len(raw) > 2 else ""
            final = "\n\n".join(p for p in (apology, base, evaluation) if p)
        except Exception as exc:
            log_error(
                f"_generate_apology: remediation agent failed - "
                f"{type(exc).__name__}: {exc}"
            )
            return routed

        if not final or final == base:
            log_debug("apology not applied (empty or identical to the answer)")
            return routed

        routed.content = final
        log_info(
            f"apology applied apology={len(apology)}c answer={len(base)}c "
            f"evaluation={len(evaluation)}c"
        )

        if routed.audio:
            routed.audio = [
                Audio(transcript=p)
                for p in (apology, base, evaluation)
                if p.strip()
            ]

        return routed

    # ------------------------------------------------------------------
    # Output finalization
    # ------------------------------------------------------------------

    @stage("finalize_output")
    async def _finalize_output(self, response: StepOutput, user_id: str) -> StepOutput:
        """Handle the response's voice output: transcribe it back to text and
        regenerate the synthesized speech.

        When the response carries audio, each item's transcript becomes the
        content and the speech is regenerated per item (the raw engine audio
        is not echoed back). Audio items are kept in order, so a remediated
        turn arrives as [apology, new answer, evaluation request].
        """
        if response.audio:
            from time import perf_counter

            from semente.services.audio.tts import agenerate_speech

            started = perf_counter()
            transcripts = [a.transcript or "" for a in response.audio]
            response.content = "\n\n".join(transcripts)
            generated = []
            for transcript in transcripts:
                if not transcript.strip():
                    continue
                speech = await agenerate_speech(text=transcript, user_id=user_id)
                if speech is None:
                    log_warning(
                        f"tts returned no audio for transcript={len(transcript)}c"
                    )
                    continue
                generated.append(speech)
            response.audio = generated
            log_info(
                f"tts synthesized {len(generated)}/{len(transcripts)} item(s) "
                f"in {(perf_counter() - started) * 1000:.0f}ms "
                f"content={len(response.content)}c"
            )

        return response


def _input_as_string(input: Any) -> Optional[str]:
    """Best-effort string conversion of the raw user input."""
    if input is None:
        return None
    if isinstance(input, str):
        return input
    if isinstance(input, (dict, list)):
        return json.dumps(input, indent=2, default=str)
    return str(input)


# ---------------------------------------------------------------------------
# Factory: manifest + domain + prompts loading
# ---------------------------------------------------------------------------

def _load_domain(manifest: Manifest):
    """Import the app's domain module and return its ``domain_spec``.

    The app's cwd is added to ``sys.path`` so the domain package (which lives
    next to ``semente.yaml``) is importable regardless of how the app is run.
    """
    import sys

    cwd = str(Path.cwd())
    if cwd not in sys.path:
        sys.path.insert(0, cwd)

    log_debug(f"importing domain module={manifest.domain_module} cwd={cwd}")
    module = importlib.import_module(manifest.domain_module)
    spec = getattr(module, "domain_spec", None)
    if spec is None:
        raise AttributeError(
            f"Domain module '{manifest.domain_module}' must expose a 'domain_spec' "
            "(a semente.domain.DomainSpec instance)."
        )
    return spec


def _apply_prompts(manifest: Manifest) -> None:
    """Point the prompts loader at the app's prompts dir.

    Priority: explicit ``prompts_dir``, then ``prompts/<language>/`` if it exists.
    """
    if manifest.prompts_dir:
        path = Path.cwd() / manifest.prompts_dir
        set_prompts_dir(path)
        log_debug(f"prompts dir={path} (manifest)")
    elif manifest.language and manifest.language.lower() != "en":
        lang_dir = Path.cwd() / "prompts" / manifest.language
        if lang_dir.exists():
            set_prompts_dir(lang_dir)
            log_debug(f"prompts dir={lang_dir} (language={manifest.language})")
        else:
            log_debug(f"prompts dir=<default> (no prompts/{manifest.language})")
    else:
        log_debug("prompts dir=<default>")


def _domain_summary(domain_spec: Any) -> str:
    """Compact inventory of a DomainSpec for the startup log."""
    tools = getattr(domain_spec, "tools", None)
    if isinstance(tools, (list, tuple)):
        tool_part = f"tools={len(tools)}"
        names = [getattr(t, "name", None) or getattr(t, "__name__", None) for t in tools]
        names = [n for n in names if n]
        if names:
            tool_part += f" names={','.join(names)}"
    elif callable(tools):
        tool_part = "tools=dynamic"
    else:
        tool_part = "tools=0"
    guardrails = getattr(domain_spec, "guardrails", None) or []
    gates = getattr(domain_spec, "gates", None) or []
    skills = getattr(domain_spec, "skills", None)
    knowledge = getattr(domain_spec, "knowledge", None)
    return (
        f"{tool_part} guardrails={len(guardrails)} gates={len(gates)} "
        f"skills={'yes' if skills is not None else 'no'} "
        f"knowledge={'yes' if knowledge is not None else 'no'}"
    )


def build_harness(
    manifest_path: str | None = None,
    *,
    gates: list | None = None,
) -> Harness:
    """Build a fresh Harness (manifest + domain + agents + gates).

    Unlike :func:`get_harness`, this never reads or writes the process cache;
    use it when the gates differ from the default app harness (for example
    ``build_app(gates=[...])``).

    ``gates`` are gate instances (or zero-argument classes); they are filtered
    by the manifest ``gates:`` list and ``DomainSpec.gates``.
    """
    import os
    from time import perf_counter

    # Import config first: it applies .env and installs the log handlers, so
    # the initialization trail below is never dropped for lack of a handler.
    import semente.configs.config  # noqa: F401

    started = perf_counter()
    log_info("Semente initialization", center=True)

    if os.getenv("SEMENTE_DEMO") == "1":
        # Demo mode (``semente launch streamlit --demo``): built-in defaults, no app files.
        manifest = Manifest(name="semente-demo", engine="bare")
        log_info("demo mode: built-in manifest (engine=bare)")
    else:
        path = manifest_path or os.getenv("SEMENTE_MANIFEST", "semente.yaml")
        manifest = Manifest.load(path)
    # Pin the engine BEFORE any sub-agent module is imported (they call
    # get_backend() at import time and must resolve to the manifest's engine).
    from semente.backends.registry import set_engine

    set_engine(manifest.engine)
    _apply_prompts(manifest)
    if os.getenv("SEMENTE_DEMO") == "1":
        from semente.domain import demo_domain_spec

        domain_spec = demo_domain_spec()
    else:
        domain_spec = _load_domain(manifest)
    log_debug(f"domain module={manifest.domain_module} {_domain_summary(domain_spec)}")

    from semente.agents.build_agent import build_agent
    from semente.agents.welcoming_agent import build_welcoming_agent
    from semente.database.session_store import store
    from semente.gates.policy.guardrails import GuardrailChain, set_active_chain

    agent = build_agent(domain_spec, manifest)
    log_info(
        f"agent name={getattr(agent, 'name', manifest.name)} "
        f"engine={manifest.engine or os.getenv('SEMENTE_ENGINE', 'agno')} "
        f"model={getattr(agent, 'model', 'default')}"
    )
    welcoming_agent = build_welcoming_agent(
        tts_enabled=manifest.features.get("tts", True),
        terms=manifest.features.get("terms-acceptance"),
        first_contact=manifest.features.get("first-contact", True),
        app_name=manifest.name,
        base_dir=manifest.source_dir,
    )
    log_debug(
        f"welcoming agent name={getattr(welcoming_agent, 'name', 'welcoming')} "
        f"tts={manifest.features.get('tts', True)} "
        f"terms={'on' if manifest.features.get('terms-acceptance') else 'off'} "
        f"first_contact={manifest.features.get('first-contact', True)}"
    )
    guardrails = GuardrailChain(domain_spec.guardrails)
    set_active_chain(guardrails)

    registered_gates = with_builtins("gates", list(gates or []), manifest.gates)
    enabled_gates = select_enabled(
        kind="gates",
        registered=[getattr(gate, "name", "") for gate in registered_gates],
        manifest_names=manifest.gates,
        domain_names=domain_spec.gates,
    )
    gate_chain = GateChain(
        [gate for gate in registered_gates if getattr(gate, "name", "") in enabled_gates]
    )
    if not registered_gates and (manifest.gates or domain_spec.gates):
        log_warning(
            "gates enabled in manifest/domain but no instances registered; "
            "pass gates=[...] to build_app or get_harness"
        )

    harness = Harness(
        agent=agent,
        welcoming_agent=welcoming_agent,
        manifest=manifest,
        store=store,
        guardrails=guardrails,
        gates=gate_chain,
        domain_spec=domain_spec,
    )
    log_info(
        f"init done in {(perf_counter() - started) * 1000:.0f}ms "
        f"store={'on' if store is not None else 'none'} "
        f"guardrails={len(guardrails.guardrails)} "
        f"gates={','.join(gate_chain.names) or 'none'}"
    )
    return harness


_harness_cache: Harness | None = None


def get_harness(manifest_path: str | None = None, *, gates: list | None = None) -> Harness:
    """Return the cached process harness, building it on first use.

    Explicit ``gates`` bypass the cache and build a fresh harness, so an app
    assembled with custom gates never inherits a cached no-gate harness.
    """
    global _harness_cache
    if gates is not None:
        log_debug("harness build: explicit gates (cache bypassed)")
        return build_harness(manifest_path, gates=gates)
    if _harness_cache is not None:
        log_debug("harness cache hit")
        return _harness_cache
    _harness_cache = build_harness(manifest_path)
    return _harness_cache