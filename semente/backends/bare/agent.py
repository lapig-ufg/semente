"""MyAgent — an agent built from scratch on the provider port.

Holds an instruction, tools, and a provider. ``run`` drives the tool loop
(the single entry point — the framework ``Agent`` protocol): one provider
round-trip, execute any tool calls (engine-neutral, via
``backends/toolkit.py`` — hooks, ``run_context``/``files`` injection, media
bag), feed results back, repeat until text or the iteration cap. Stateless
by design (no history between runs) — sessions belong to whoever drives
the agent.

``from_spec`` makes it speak the framework's ``Agent`` protocol, so
``BareBackend`` routes every spec here. Structured output and knowledge are
planned next (DECISIONS.md).

Multimodal (``media.py``): ``AgentInput.images``/``audio``/``files`` become
provider-neutral wire parts on the first round's user turn — all three
kinds go to the model; ``files`` additionally ride into tools declaring a
``files`` parameter (framework convention).

Event system (``events.py``): ``subscribe(AgentEvents.X, handler)`` hooks
run boundaries (``AGENT_START``/``AGENT_END``) and each tool execution
(``TOOL_EXECUTION_START``/``TOOL_EXECUTION_END``). Handlers get one mutable
event object — observe fields, or assign them to customize: on
``TOOL_EXECUTION_START`` the agent executes whatever ``tool_name``/``args``
the event carries after all handlers ran (mutations never touch the provider
wire — the model's own call is echoed back verbatim).

Skills (``semente.skills``): ``skills`` is a ``Skills`` object or a
callable ``(run_context) -> Skills | None`` resolved against the run's
state — the same pattern as ``instructions`` and ``tools``. Building a
``Skills`` from directories is the caller's job (``load_skills``); every
run injects the ``<skills_system>`` snippet + the skill access tools.
``from_spec`` does NOT re-inject ``spec.skills`` — the framework's
``_with_skills`` bakes them into the spec before this backend builds
(build_agent.py), so injecting again would duplicate the snippet.
"""

from __future__ import annotations

from typing import Callable

from semente.backends.base import AgentInput, AgentSpec, AgentTurn
from semente.backends.bare.events import (
    AgentEndEvent,
    AgentEvents,
    AgentMessage,
    AgentStartEvent,
    EventBus,
    ToolExecutionEndEvent,
    ToolExecutionStartEvent,
)
from semente.backends.bare.media import to_wire_parts
from semente.backends.bare.metrics import AgentMetrics
from semente.backends.bare.providers import GenerateResult, GeminiProvider, Provider, ToolCall
from semente.backends.toolkit import StateContext, arun_tool, expand_tools, new_media_bag, run_tool
from semente.logging import log_debug, log_error, log_info, log_warning
from semente.skills import Skills
from semente.tools.types import Input, Tool

_MAX_TOOL_ITERATIONS = 10  # ponytail: cap the loop; raise if a domain needs more


class MyAgent:
    """One system instruction + tools + one provider = one tool loop."""

    def __init__(
        self,
        instructions: str | Callable[..., str],
        provider: Provider | None = None,
        model_id: str | None = None,
        tools: list[Tool] | Callable[[StateContext], list[Tool]] | None = None,
        events: EventBus | None = None,
        skills: Skills | Callable[..., Skills | None] | None = None,
        name: str | None = None,
    ):
        self.name = name or "bare-agent"
        self.instructions = instructions
        self.provider = provider or GeminiProvider(model_id=model_id)
        self.model_id = model_id or getattr(self.provider, "default_model", None)
        self.tools = tools
        self.events = events or EventBus()
        self.skills = skills

    @property
    def model(self) -> str:
        """``provider/model`` label used by startup and run logs."""
        provider = getattr(self.provider, "name", "provider")
        return f"{provider}/{self.model_id or 'default'}"

    def subscribe(self, event: AgentEvents, handler: Callable) -> None:
        """Observe or customize runs — see ``events.py`` for payloads."""
        self.events.subscribe(event, handler)

    def _resolve_instructions(self, ctx: StateContext) -> str:
        if callable(self.instructions):
            try:
                return self.instructions(ctx)
            except TypeError:
                return self.instructions()
        return self.instructions

    def _resolve_skills(self, ctx: StateContext) -> Skills | None:
        """Static ``Skills``, a callable against the run's state, or None.

        A callable may return a ``Skills`` or ``None`` (no skills this
        run). Errors degrade to no skills — the run must not crash on a
        bad factory.
        """
        raw = self.skills
        if callable(raw) and not isinstance(raw, Skills):
            try:
                raw = raw(ctx)
            except TypeError:
                raw = raw()
            except Exception as e:
                log_warning(f"skills callable failed: {e}")
                return None
        return raw if isinstance(raw, Skills) else None

    def _resolve_tools(self, ctx: StateContext) -> list[Tool]:
        """Static list, or a callable resolved against the run's state."""
        if self.tools is None:
            return []
        if callable(self.tools) and not isinstance(self.tools, list):
            try:
                raw = self.tools(ctx)
            except TypeError:
                raw = self.tools()
        else:
            raw = self.tools or []
        return expand_tools(list(raw))

    def _execute(self, input: AgentInput, ctx: StateContext, media_bag: dict) -> tuple[str, AgentMetrics]:
        """Run the tool loop; media artifacts land in ``media_bag``.

        One flat loop: generate over the accumulated history, break when the
        model answers without tool calls, otherwise execute the calls, feed
        the results back, and generate again — capped at
        ``_MAX_TOOL_ITERATIONS`` provider rounds. The cap round's calls are
        NOT executed (their results could never be fed back — running them
        would be wasted side effects); the last text is returned with a
        warning. Emits ``AGENT_START`` on entry, per-tool execution events
        around each tool, and ``AGENT_END`` with the neutral message log on
        completion (no ``AGENT_END`` when the provider or a tool raises —
        the run itself failed; handler exceptions are swallowed by the bus).

        Multimodal in (D11): ``input.images``/``audio``/``files`` become
        provider-neutral wire parts on the first round's user turn (all
        three kinds go to the model); ``input.files`` additionally ride as
        ``input_files`` so tools declaring a ``files`` parameter receive
        them (framework convention, agno/ADK parity).

        Returns ``(text, metrics)``: the run's ``AgentMetrics`` — every
        round and tool execution recorded as they happen (token counts are
        cumulative wire usage, last round wins; timings via ``perf_counter``).
        """
        from time import perf_counter

        message = input.text or ""
        media = to_wire_parts(images=input.images, audio=input.audio, files=input.files)

        metrics = AgentMetrics.start(self.provider.name, self.model_id)
        self.events.emit(AgentEvents.AGENT_START, AgentStartEvent(session_state=ctx.session_state))
        messages: list[AgentMessage] = [AgentMessage(role="user", content=message)]

        system = self._resolve_instructions(ctx)
        resolved = self._resolve_tools(ctx)
        skills = self._resolve_skills(ctx)
        if skills is not None:
            # Snippet + access tools ship together: the snippet tells the
            # model to call the tools, so it must be on the same wire.
            system = system + "\n\n" + skills.get_system_prompt_snippet()
            resolved = resolved + skills.get_tools()

        log_info(
            f"agent={self.name} start provider={self.provider.name} "
            f"model={self.model_id} input={len(message)}c "
            f"tools={len(resolved)} media={len(media)} skills={skills is not None}"
        )

        input_files = list(input.files or [])
        history: list = [self.provider.user_turn(message, media)]
        for round_no in range(_MAX_TOOL_ITERATIONS):
            log_debug(
                f"agent={self.name} round={round_no + 1} history={len(history)} "
                f"tools={len(resolved)}"
            )
            round_start = perf_counter()
            result = self.provider.generate(
                system, history=history, model_id=self.model_id, tools=resolved or None
            )
            round_duration = perf_counter() - round_start
            metrics.record_round(usage=result.usage, round_duration=round_duration)
            log_debug(
                f"agent={self.name} round={round_no + 1} done in {round_duration * 1000:.0f}ms "
                f"text={len(result.text)}c calls={[c.name for c in result.tool_calls]} "
                f"usage={result.usage or {}}"
            )
            if result.turn is not None:
                history.append(result.turn)

            if not result.tool_calls:
                break  # final answer

            if round_no == _MAX_TOOL_ITERATIONS - 1:
                log_warning(
                    f"agent={self.name} tool loop hit the cap "
                    f"({_MAX_TOOL_ITERATIONS} rounds); returning last text"
                )
                break

            messages.extend(
                AgentMessage(
                    role="assistant",
                    tool_name=call.name,
                    tool_call_id=call.id,
                    args=dict(call.args),
                )
                for call in result.tool_calls
            )
            outputs = [
                (
                    call,
                    self._run_one(
                        call, resolved, ctx, media_bag, messages, metrics, input_files
                    ),
                )
                for call in result.tool_calls
            ]
            history.extend(self.provider.tool_results_turn(outputs))

        messages.append(AgentMessage(role="assistant", content=result.text))
        self.events.emit(AgentEvents.AGENT_END, AgentEndEvent(messages=messages))
        metrics.finish()
        log_info(
            f"agent={self.name} done in {metrics.duration * 1000:.0f}ms "
            f"rounds={metrics.provider_rounds} content={len(result.text)}c "
            f"tool_calls={len(metrics.tools)} "
            f"tokens={metrics.tokens.get('input_tokens', 0)}/"
            f"{metrics.tokens.get('output_tokens', 0)}"
        )
        return result.text, metrics

    async def _aexecute(
        self, input: AgentInput, ctx: StateContext, media_bag: dict
    ) -> tuple[str, AgentMetrics]:
        """Async version of :meth:`_execute` (provider + tools awaited)."""
        from time import perf_counter

        message = input.text or ""
        media = to_wire_parts(images=input.images, audio=input.audio, files=input.files)

        metrics = AgentMetrics.start(self.provider.name, self.model_id)
        self.events.emit(AgentEvents.AGENT_START, AgentStartEvent(session_state=ctx.session_state))
        messages: list[AgentMessage] = [AgentMessage(role="user", content=message)]

        system = self._resolve_instructions(ctx)
        resolved = self._resolve_tools(ctx)
        skills = self._resolve_skills(ctx)
        if skills is not None:
            system = system + "\n\n" + skills.get_system_prompt_snippet()
            resolved = resolved + skills.get_tools()

        log_info(
            f"agent={self.name} start provider={self.provider.name} "
            f"model={self.model_id} input={len(message)}c "
            f"tools={len(resolved)} media={len(media)} skills={skills is not None}"
        )

        input_files = list(input.files or [])
        history: list = [self.provider.user_turn(message, media)]
        for round_no in range(_MAX_TOOL_ITERATIONS):
            log_debug(
                f"agent={self.name} round={round_no + 1} history={len(history)} "
                f"tools={len(resolved)}"
            )
            round_start = perf_counter()
            result = await self.provider.agenerate(
                system, history=history, model_id=self.model_id, tools=resolved or None
            )
            round_duration = perf_counter() - round_start
            metrics.record_round(usage=result.usage, round_duration=round_duration)
            log_debug(
                f"agent={self.name} round={round_no + 1} done in {round_duration * 1000:.0f}ms "
                f"text={len(result.text)}c calls={[c.name for c in result.tool_calls]} "
                f"usage={result.usage or {}}"
            )
            if result.turn is not None:
                history.append(result.turn)

            if not result.tool_calls:
                break

            if round_no == _MAX_TOOL_ITERATIONS - 1:
                log_warning(
                    f"agent={self.name} tool loop hit the cap "
                    f"({_MAX_TOOL_ITERATIONS} rounds); returning last text"
                )
                break

            messages.extend(
                AgentMessage(
                    role="assistant",
                    tool_name=call.name,
                    tool_call_id=call.id,
                    args=dict(call.args),
                )
                for call in result.tool_calls
            )
            outputs = [
                (
                    call,
                    await self._arun_one(
                        call, resolved, ctx, media_bag, messages, metrics, input_files
                    ),
                )
                for call in result.tool_calls
            ]
            history.extend(self.provider.tool_results_turn(outputs))

        messages.append(AgentMessage(role="assistant", content=result.text))
        self.events.emit(AgentEvents.AGENT_END, AgentEndEvent(messages=messages))
        metrics.finish()
        log_info(
            f"agent={self.name} done in {metrics.duration * 1000:.0f}ms "
            f"rounds={metrics.provider_rounds} content={len(result.text)}c "
            f"tool_calls={len(metrics.tools)} "
            f"tokens={metrics.tokens.get('input_tokens', 0)}/"
            f"{metrics.tokens.get('output_tokens', 0)}"
        )
        return result.text, metrics

    def _run_one(
        self,
        call: ToolCall,
        tools: list[Tool],
        ctx: StateContext,
        media_bag: dict,
        messages: list[AgentMessage],
        metrics: AgentMetrics,
        input_files: list | None = None,
    ) -> str:
        """Resolve and execute one tool call, events around it.

        ``TOOL_EXECUTION_START`` fires before lookup: the agent executes the
        ``tool_name``/``args`` the event carries after all handlers ran
        (rename redirects to another tool; unknown name -> "Unknown tool").
        The provider echo (``outputs``) always pairs the ORIGINAL call —
        mutations never touch the wire. ``TOOL_EXECUTION_END`` fires with
        ``is_error`` for unknown tools and tool exceptions (then raised).
        Execution is timed into ``metrics`` (name, duration, is_error).
        ``input_files`` (the run's attached files) is injected into any tool
        declaring a ``files`` parameter — the framework convention.
        """
        from time import perf_counter

        start = ToolExecutionStartEvent(
            tool_call_id=call.id, tool_name=call.name, args=dict(call.args)
        )
        self.events.emit(AgentEvents.TOOL_EXECUTION_START, start)

        executed = perf_counter()
        tool = next((t for t in tools if getattr(t, "name", None) == start.tool_name), None)
        if tool is None:
            log_warning(
                f"agent={self.name} unknown tool={start.tool_name} "
                f"available={[getattr(t, 'name', '?') for t in tools]}"
            )
            metrics.record_tool(start.tool_name, perf_counter() - executed, is_error=True)
            end = ToolExecutionEndEvent(
                tool_call_id=call.id,
                tool_name=start.tool_name,
                result=f"Unknown tool: {start.tool_name}",
                is_error=True,
            )
            messages.append(AgentMessage(role="tool", content=end.result, tool_name=start.tool_name, tool_call_id=call.id))
            self.events.emit(AgentEvents.TOOL_EXECUTION_END, end)
            return end.result

        try:
            result = run_tool(tool, start.args, ctx, media_bag, input_files=input_files)
        except Exception as e:
            metrics.record_tool(start.tool_name, perf_counter() - executed, is_error=True)
            end = ToolExecutionEndEvent(
                tool_call_id=call.id, tool_name=start.tool_name, result=str(e), is_error=True
            )
            self.events.emit(AgentEvents.TOOL_EXECUTION_END, end)
            raise
        metrics.record_tool(start.tool_name, perf_counter() - executed, is_error=False)
        end = ToolExecutionEndEvent(
            tool_call_id=call.id, tool_name=start.tool_name, result=result, is_error=False
        )
        messages.append(
            AgentMessage(role="tool", content=result, tool_name=start.tool_name, tool_call_id=call.id)
        )
        self.events.emit(AgentEvents.TOOL_EXECUTION_END, end)
        return result

    async def _arun_one(
        self,
        call: ToolCall,
        tools: list[Tool],
        ctx: StateContext,
        media_bag: dict,
        messages: list[AgentMessage],
        metrics: AgentMetrics,
        input_files: list | None = None,
    ) -> str:
        """Async version of :meth:`_run_one` (tools awaited/offloaded)."""
        from time import perf_counter

        start = ToolExecutionStartEvent(
            tool_call_id=call.id, tool_name=call.name, args=dict(call.args)
        )
        self.events.emit(AgentEvents.TOOL_EXECUTION_START, start)

        executed = perf_counter()
        tool = next((t for t in tools if getattr(t, "name", None) == start.tool_name), None)
        if tool is None:
            log_warning(
                f"agent={self.name} unknown tool={start.tool_name} "
                f"available={[getattr(t, 'name', '?') for t in tools]}"
            )
            metrics.record_tool(start.tool_name, perf_counter() - executed, is_error=True)
            end = ToolExecutionEndEvent(
                tool_call_id=call.id,
                tool_name=start.tool_name,
                result=f"Unknown tool: {start.tool_name}",
                is_error=True,
            )
            messages.append(AgentMessage(role="tool", content=end.result, tool_name=start.tool_name, tool_call_id=call.id))
            self.events.emit(AgentEvents.TOOL_EXECUTION_END, end)
            return end.result

        try:
            result = await arun_tool(tool, start.args, ctx, media_bag, input_files=input_files)
        except Exception as e:
            metrics.record_tool(start.tool_name, perf_counter() - executed, is_error=True)
            end = ToolExecutionEndEvent(
                tool_call_id=call.id, tool_name=start.tool_name, result=str(e), is_error=True
            )
            self.events.emit(AgentEvents.TOOL_EXECUTION_END, end)
            raise
        metrics.record_tool(start.tool_name, perf_counter() - executed, is_error=False)
        end = ToolExecutionEndEvent(
            tool_call_id=call.id, tool_name=start.tool_name, result=result, is_error=False
        )
        messages.append(
            AgentMessage(role="tool", content=result, tool_name=start.tool_name, tool_call_id=call.id)
        )
        self.events.emit(AgentEvents.TOOL_EXECUTION_END, end)
        return result

    @classmethod
    def from_spec(cls, spec: AgentSpec) -> MyAgent:
        """Build from the engine-neutral ``AgentSpec``."""
        provider = None
        if spec.model:
            from semente.models import get_provider

            provider = get_provider(spec.model.provider).build("bare", spec.model)
        return cls(
            instructions=spec.instructions,
            provider=provider,
            model_id=spec.model.model_id if spec.model else None,
            tools=spec.tools or None,
            name=spec.name,
        )

    def run(self, input: AgentInput) -> AgentTurn:
        """Framework run primitive — the single entry point.

        One ``AgentInput`` in (text + images + audio + files + state + the
        tool-facing ``run_input``), one ``AgentTurn`` out (text + media +
        metrics). Media go to the model on the first round; files also ride
        to tools declaring ``files``, and the complete ``Input`` is available
        as ``run_context.input``.
        """
        from time import perf_counter

        run_input = input.run_input or Input(
            input=input.text or "",
            images=list(input.images or []),
            audios=list(input.audio or []),
            files=list(input.files or []),
        )
        ctx = StateContext(input.session_state or {}, input.user_id, run_input)
        media_bag = new_media_bag()
        started = perf_counter()
        try:
            text, metrics = self._execute(input, ctx, media_bag)
        except Exception:
            log_error(
                f"agent={self.name} failed after "
                f"{(perf_counter() - started) * 1000:.0f}ms",
                exc_info=True,
            )
            raise
        return AgentTurn(
            content=text,
            images=media_bag["images"] or None,
            videos=media_bag["videos"] or None,
            audio=media_bag["audios"] or None,
            files=media_bag["files"] or None,
            metrics=metrics.to_dict(),
        )

    async def arun(self, input: AgentInput) -> AgentTurn:
        """Async version of :meth:`run` (provider + tools awaited)."""
        from time import perf_counter

        run_input = input.run_input or Input(
            input=input.text or "",
            images=list(input.images or []),
            audios=list(input.audio or []),
            files=list(input.files or []),
        )
        ctx = StateContext(input.session_state or {}, input.user_id, run_input)
        media_bag = new_media_bag()
        started = perf_counter()
        try:
            text, metrics = await self._aexecute(input, ctx, media_bag)
        except Exception:
            log_error(
                f"agent={self.name} failed after "
                f"{(perf_counter() - started) * 1000:.0f}ms",
                exc_info=True,
            )
            raise
        return AgentTurn(
            content=text,
            images=media_bag["images"] or None,
            videos=media_bag["videos"] or None,
            audio=media_bag["audios"] or None,
            files=media_bag["files"] or None,
            metrics=metrics.to_dict(),
        )
