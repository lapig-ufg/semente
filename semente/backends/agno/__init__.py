"""Agno backend — the reference engine implementation.

Implements the Semente engine port (``EngineBackend``) on top of Agno. All
Agno imports for agent construction live here; the rest of Semente is
engine-free. Native Semente ``Tool``s are converted to agno ``Function``s at
this boundary.
"""

from __future__ import annotations

import functools
import inspect
from time import perf_counter
from typing import Any

from agno.agent import Agent as AgnoAgent
from agno.media import Audio as EAudio
from agno.media import File as EFile
from agno.media import Image as EImage
from agno.tools.function import Function

from semente.backends.agno.media import to_engine_media, to_engine_result
from semente.backends.agno.models import build_model
from semente.backends.base import Agent, AgentInput, AgentSpec, AgentTurn, EngineBackend
from semente.backends.toolkit import tool_schema
from semente.configs.config import config
from semente.logging import is_enabled, log_debug, log_error, log_info, short
from semente.tools.types import Input, Tool

_RUN_INPUT_KEY = "__semente_run_input__"


def _metrics_summary(metrics: Any) -> str:
    """Compact one-line summary of an agno ``Metrics`` object (or dict)."""
    if metrics is None:
        return "none"

    def get(name):
        if isinstance(metrics, dict):
            return metrics.get(name)
        return getattr(metrics, name, None)

    if get("input_tokens") is None:
        return "none"
    return (
        f"tokens={get('input_tokens')}/{get('output_tokens')} "
        f"duration={get('duration')}"
    )


def _build_model(spec_model):
    if spec_model is None:
        return build_model(config.PRIMARY_MODEL_PROVIDER, config.PRIMARY_MODEL_ID)
    return build_model(spec_model.provider, spec_model.model_id)


class _RunInputContext:
    """Agno ``RunContext`` proxy that adds the current run's ``Input``.

    Agno's RunContext is a dataclass we do not own; wrapping it keeps
    ``run_context.input`` working consistently with the bare and ADK
    backends while delegating every other attribute to the real context.
    """

    def __init__(self, run_context, run_input: Input | None = None):
        object.__setattr__(self, "_run_context", run_context)
        object.__setattr__(self, "_run_input", run_input or Input())

    @property
    def input(self) -> Input:
        return object.__getattribute__(self, "_run_input")

    @property
    def session_state(self):
        return object.__getattribute__(self, "_run_context").session_state

    @session_state.setter
    def session_state(self, value):
        object.__getattribute__(self, "_run_context").session_state = value

    @property
    def user_id(self):
        return getattr(object.__getattribute__(self, "_run_context"), "user_id", None)

    @property
    def messages(self):
        return getattr(object.__getattribute__(self, "_run_context"), "messages", None)

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_run_context"), name)

    def __setattr__(self, name, value):
        if name in {"_run_context", "_run_input"}:
            object.__setattr__(self, name, value)
        else:
            setattr(object.__getattribute__(self, "_run_context"), name, value)


def _get_run_input(run_context) -> Input:
    """Resolve the current ``Input`` from a real or proxied run context."""
    if run_context is None:
        return Input()
    candidate = getattr(run_context, "input", None)
    if isinstance(candidate, Input):
        return candidate
    state = getattr(run_context, "session_state", None) or {}
    if isinstance(state, dict):
        candidate = state.get(_RUN_INPUT_KEY)
        if isinstance(candidate, Input):
            return candidate
    return Input()


def _tool_entrypoint(func):
    """Wrap a native tool func with framework-managed ``Input`` injection."""
    sig = inspect.signature(func)
    wants_run_context = "run_context" in sig.parameters
    wants_files = "files" in sig.parameters
    wants_run_input = "run_input" in sig.parameters
    name = getattr(func, "__name__", "tool")

    def _managed(run_context, files):
        run_input = _get_run_input(run_context)
        values = {}
        if wants_run_context:
            values["run_context"] = (
                _RunInputContext(run_context, run_input)
                if run_context is not None
                else None
            )
        if wants_files:
            values["files"] = files
        if wants_run_input:
            values["run_input"] = run_input
        return values

    def _start(args, kwargs):
        if is_enabled():
            log_debug(
                f"tool={name} start "
                f"args={short({'args': list(args), 'kwargs': kwargs})}"
            )

    def _done(started, result):
        if is_enabled():
            log_debug(
                f"tool={name} ok in {(perf_counter() - started) * 1000:.0f}ms "
                f"result={short(result)}"
            )

    def _failed(started, error):
        # The adapter logs the traceback; this line adds the tool + args context.
        log_error(
            f"tool={name} failed after {(perf_counter() - started) * 1000:.0f}ms "
            f"error={type(error).__name__}: {error}"
        )

    if inspect.iscoroutinefunction(func):

        async def entrypoint(*args, run_context=None, files=None, **kwargs):
            for managed_name in ("run_context", "files", "run_input"):
                kwargs.pop(managed_name, None)
            started = perf_counter()
            _start(args, kwargs)
            try:
                result = to_engine_result(
                    await func(*args, **kwargs, **_managed(run_context, files))
                )
            except Exception as error:
                _failed(started, error)
                raise
            _done(started, result)
            return result

    else:

        def entrypoint(*args, run_context=None, files=None, **kwargs):
            for managed_name in ("run_context", "files", "run_input"):
                kwargs.pop(managed_name, None)
            started = perf_counter()
            _start(args, kwargs)
            try:
                result = to_engine_result(
                    func(*args, **kwargs, **_managed(run_context, files))
                )
            except Exception as error:
                _failed(started, error)
                raise
            _done(started, result)
            return result

    entrypoint.__name__ = getattr(func, "__name__", "tool")
    return entrypoint


def _wrap_result_conversion(func):
    """Wrap a raw tool func so its Semente ToolResult becomes an agno ToolResult."""
    if inspect.iscoroutinefunction(func):

        @functools.wraps(func)
        async def wrapped(*args, **kwargs):
            return to_engine_result(await func(*args, **kwargs))

    else:

        @functools.wraps(func)
        def wrapped(*args, **kwargs):
            return to_engine_result(func(*args, **kwargs))

    return wrapped


def _to_agno_function(tool: Tool) -> Function:
    """Convert a native Tool to an agno Function (schema built by the shared seam)."""
    schema = tool_schema(tool)
    return Function(
        name=schema["name"],
        description=schema["description"],
        parameters=schema["parameters"],
        entrypoint=_tool_entrypoint(tool.func),
        tool_hooks=tool.tool_hooks or None,
        skip_entrypoint_processing=True,
    )


def _convert_tools(raw) -> list:
    """Convert native Tools/toolkits to agno Functions; pass agno objects through."""
    result = []
    for t in raw or []:
        if isinstance(t, Tool):
            result.append(_to_agno_function(t))
        elif hasattr(t, "functions") and isinstance(t.functions, dict):
            result.extend(_to_agno_function(f) for f in t.functions.values())
        else:
            result.append(t)
    return result


def _wrap_tools(tools):
    """Wrap a tools list or callable factory so native Tools are converted."""
    if callable(tools) and not isinstance(tools, (list, tuple)):

        def factory(run_context=None, **kwargs):
            if run_context is None:
                raw = tools()
            else:
                proxy = _RunInputContext(run_context, _get_run_input(run_context))
                try:
                    raw = tools(proxy)
                except TypeError:
                    raw = tools()
            return _convert_tools(raw)

        return factory
    return _convert_tools(tools)


class AgnoAgentAdapter:
    """Adapts an Agno Agent to the Semente ``Agent`` protocol."""

    def __init__(self, agent: AgnoAgent, name: str = "agno-agent", model: str = "default"):
        self.agent = agent
        self.name = name
        self.model = model

    def run(self, input: AgentInput) -> AgentTurn:
        state = input.session_state if input.session_state is not None else {}
        run_input = input.run_input or Input(
            input=input.text or "",
            images=list(input.images or []),
            audios=list(input.audio or []),
            files=list(input.files or []),
        )
        log_info(
            f"agent={self.name} start model={self.model} "
            f"input={len(input.text or '')}c "
            f"media=img:{len(input.images or [])},aud:{len(input.audio or [])},"
            f"file:{len(input.files or [])}"
        )
        started = perf_counter()
        # Agno creates the RunContext internally; a private transient key on
        # the shared session state lets the tool wrapper resolve the Input.
        state[_RUN_INPUT_KEY] = run_input
        try:
            response = self.agent.run(
                input.text,
                images=[to_engine_media(i, EImage) for i in input.images] if input.images else None,
                audio=[to_engine_media(a, EAudio) for a in input.audio] if input.audio else None,
                files=[to_engine_media(f, EFile) for f in input.files] if input.files else None,
                user_id=input.user_id,
                session_state=state,
            )
        except Exception:
            log_error(
                f"agent={self.name} failed after "
                f"{(perf_counter() - started) * 1000:.0f}ms model={self.model}",
                exc_info=True,
            )
            raise
        finally:
            state.pop(_RUN_INPUT_KEY, None)

        content = response.content
        structured = None
        if content is not None and not isinstance(content, str):
            structured = content.model_dump() if hasattr(content, "model_dump") else content
            content = ""

        log_info(
            f"agent={self.name} done in {(perf_counter() - started) * 1000:.0f}ms "
            f"content={len(content or '')}c structured={'yes' if structured else 'no'} "
            f"media=img:{len(response.images or [])},aud:{len(response.audio or [])} "
            f"{_metrics_summary(response.metrics)}"
        )

        return AgentTurn(
            content=content or "",
            structured=structured,
            images=response.images,
            videos=response.videos,
            audio=response.audio,
            files=response.files,
            metrics=response.metrics,
        )

    async def arun(self, input: AgentInput) -> AgentTurn:
        """Async version of :meth:`run` (Agno ``arun``)."""
        state = input.session_state if input.session_state is not None else {}
        run_input = input.run_input or Input(
            input=input.text or "",
            images=list(input.images or []),
            audios=list(input.audio or []),
            files=list(input.files or []),
        )
        log_info(
            f"agent={self.name} start model={self.model} "
            f"input={len(input.text or '')}c "
            f"media=img:{len(input.images or [])},aud:{len(input.audio or [])},"
            f"file:{len(input.files or [])}"
        )
        started = perf_counter()
        state[_RUN_INPUT_KEY] = run_input
        try:
            response = await self.agent.arun(
                input.text,
                images=[to_engine_media(i, EImage) for i in input.images] if input.images else None,
                audio=[to_engine_media(a, EAudio) for a in input.audio] if input.audio else None,
                files=[to_engine_media(f, EFile) for f in input.files] if input.files else None,
                user_id=input.user_id,
                session_state=state,
            )
        except Exception:
            log_error(
                f"agent={self.name} failed after "
                f"{(perf_counter() - started) * 1000:.0f}ms model={self.model}",
                exc_info=True,
            )
            raise
        finally:
            state.pop(_RUN_INPUT_KEY, None)

        content = response.content
        structured = None
        if content is not None and not isinstance(content, str):
            structured = content.model_dump() if hasattr(content, "model_dump") else content
            content = ""

        log_info(
            f"agent={self.name} done in {(perf_counter() - started) * 1000:.0f}ms "
            f"content={len(content or '')}c structured={'yes' if structured else 'no'} "
            f"media=img:{len(response.images or [])},aud:{len(response.audio or [])} "
            f"{_metrics_summary(response.metrics)}"
        )

        return AgentTurn(
            content=content or "",
            structured=structured,
            images=response.images,
            videos=response.videos,
            audio=response.audio,
            files=response.files,
            metrics=response.metrics,
        )


class AgnoBackend(EngineBackend):
    name = "agno"

    def build_agent(self, spec: AgentSpec) -> Agent:
        instructions = spec.instructions
        if callable(instructions):
            original_instructions = instructions

            def instructions(run_context):
                if run_context is None:
                    try:
                        return original_instructions()
                    except TypeError:
                        return original_instructions(None)
                proxy = _RunInputContext(
                    run_context, _get_run_input(run_context)
                )
                try:
                    return original_instructions(proxy)
                except TypeError:
                    return original_instructions()

        model = _build_model(spec.model)
        model_label = (
            f"{spec.model.provider}/{spec.model.model_id}"
            if spec.model
            else f"{config.PRIMARY_MODEL_PROVIDER}/{config.PRIMARY_MODEL_ID}"
        )
        log_debug(
            f"agno build name={spec.name} model={model_label} "
            f"debug_mode={config.DEBUG_MODE} "
            f"output_schema={'yes' if spec.output_schema is not None else 'no'} "
            f"knowledge={'yes' if spec.knowledge is not None else 'no'}"
        )
        agent = AgnoAgent(
            name=spec.name,
            tools=_wrap_tools(spec.tools),
            markdown=True,
            use_instruction_tags=False,
            instructions=instructions,
            cache_callables=False,
            output_schema=spec.output_schema,
            use_json_mode=spec.output_schema is not None,
            knowledge=spec.knowledge,
            search_knowledge=spec.knowledge is not None,
            add_search_knowledge_instructions=spec.knowledge is not None,
            model=model,
            add_datetime_to_context=True,
            timezone_identifier="America/Sao_Paulo",
            debug_mode=config.DEBUG_MODE,
        )
        return AgnoAgentAdapter(agent, name=spec.name, model=model_label)

    def supports(self, capability: str) -> bool:
        return capability in {"structured_output", "multimodal_in", "media_out"}
