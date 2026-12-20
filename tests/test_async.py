"""Async pipeline parity and the sync facade."""

from __future__ import annotations

import asyncio

from semente.core.harness import Harness
from semente.core.types import StepOutput
from semente.manifest import Manifest


class _DualAgent:
    name = "dual"
    model = "fake"

    def __init__(self):
        self.sync_calls = 0
        self.async_calls = 0

    def run(self, agent_input):
        self.sync_calls += 1
        return StepOutput(content="sync")

    async def arun(self, agent_input):
        self.async_calls += 1
        return StepOutput(content="async")


class _SyncOnlyAgent:
    name = "sync-only"
    model = "fake"

    def __init__(self):
        self.calls = 0

    def run(self, agent_input):
        self.calls += 1
        return StepOutput(content="sync-only")


class _Store:
    def __init__(self, state):
        self.state = state

    def get(self, user_id, session_id):
        return {"session_state": self.state, "runs": []}

    def save(self, *args, **kwargs):
        return None


def _harness(agent, store=None):
    harness = Harness(
        agent=agent,
        welcoming_agent=object(),
        manifest=Manifest(name="test-app"),
        store=store,
    )
    harness._needs_onboarding = lambda state, user_id: False
    harness._summarize_conversation = lambda *args, **kwargs: None
    harness._interaction_assessment_enabled = lambda: False
    harness._finalize_output = lambda response, user_id: response
    harness._finalize_pending_history = lambda *args, **kwargs: None
    return harness


def test_arun_prefers_the_async_agent_path():
    agent = _DualAgent()
    out = asyncio.run(_harness(agent).arun(user_id="u", session_id="s", input="hi"))

    assert out.content == "async"
    assert out.run_id
    assert (agent.async_calls, agent.sync_calls) == (1, 0)


def test_run_uses_the_async_pipeline():
    agent = _DualAgent()
    out = _harness(agent).run(user_id="u", session_id="s", input="hi")

    assert out.content == "async"
    assert agent.async_calls == 1
    assert agent.sync_calls == 0


def test_sync_facade_works_inside_a_running_loop():
    agent = _DualAgent()
    harness = _harness(agent)

    async def main():
        return harness.run(user_id="u", session_id="s", input="hi")

    assert asyncio.run(main()).content == "async"


def test_arun_falls_back_to_sync_only_agents():
    agent = _SyncOnlyAgent()
    out = asyncio.run(_harness(agent).arun(user_id="u", session_id="s", input="hi"))

    assert out.content == "sync-only"
    assert agent.calls == 1


def test_aget_session_state_reads_through_the_store():
    harness = _harness(_DualAgent(), store=_Store({"step": "persona"}))

    state = asyncio.run(harness.aget_session_state(user_id="u", session_id="s"))

    assert state == {"step": "persona"}


def test_fallback_agent_arun_retries_async_primary():
    from semente.backends.base import AgentInput, AgentTurn, FallbackAgent

    class Failing:
        name = "primary"
        model = "primary"

        async def arun(self, agent_input):
            raise RuntimeError("primary down")

        def run(self, agent_input):
            raise RuntimeError("primary down")

    class Fallback:
        name = "fallback"
        model = "fallback"

        async def arun(self, agent_input):
            return AgentTurn(content="fallback")

        def run(self, agent_input):
            return AgentTurn(content="fallback")

    out = asyncio.run(FallbackAgent(Failing(), Fallback()).arun(AgentInput(text="hi")))
    assert out.content == "fallback"


def test_bare_agent_arun_with_a_sync_provider():
    from semente.backends.base import AgentInput
    from semente.backends.bare.agent import MyAgent
    from semente.backends.bare.providers.base import GenerateResult, Provider

    class FakeProvider(Provider):
        name = "fake"

        def generate(self, system, **kwargs):
            return GenerateResult(text="bare async")

    agent = MyAgent(instructions="hi", provider=FakeProvider(), name="bare")
    out = asyncio.run(agent.arun(AgentInput(text="hi")))
    assert out.content == "bare async"
