import pytest

from semente.agents.build_agent import build_agent
from semente.backends.base import AgentInput
from semente.backends.bare.providers import GenerateResult, Provider
from semente.domain import DomainSpec
from semente.manifest import Manifest
from semente.models import ModelProvider, RouterAgent, register_provider


class _Echo(Provider):
    name = "echo"

    def __init__(self, model_id):
        self.model_id = model_id

    def generate(self, system, message=None, model_id=None, tools=None, history=None, media=None):
        text = history[-1]["content"] if history else message
        return GenerateResult(text=f"{self.model_id}:{text}")


class FakeProvider(ModelProvider):
    name = "fake"

    def for_bare(self, spec):
        return _Echo(spec.model_id)


def manifest(models):
    return Manifest(name="t", engine="bare", models=models)


ROUTED = {
    "primary": {"provider": "fake", "id": "light"},
    "routes": {"heavy": {"provider": "fake", "id": "big", "thinking": "high"}},
}


@pytest.fixture(autouse=True)
def _provider():
    register_provider(FakeProvider)


def test_routes_light_and_heavy_turns():
    agent = build_agent(DomainSpec(name="t"), manifest(ROUTED))
    assert isinstance(agent, RouterAgent)
    assert agent.run(AgentInput(text="oi")).content.startswith("light:")
    assert agent.run(AgentInput(text="x" * 600)).content.startswith("big:")
    out = agent.run(AgentInput(text="compare X e Y"))
    assert out.content.startswith("big:")
    assert out.metrics["route"] == "heavy"


def test_router_options_reach_evaluator():
    models = {**ROUTED, "router": {"evaluator": "heuristic", "options": {"min_chars": 20}}}
    agent = build_agent(DomainSpec(name="t"), manifest(models))
    assert agent.run(AgentInput(text="x" * 25)).content.startswith("big:")
    assert agent.run(AgentInput(text="x" * 10)).content.startswith("light:")


def test_without_routes_it_is_inert():
    agent = build_agent(DomainSpec(name="t"), manifest({"primary": ROUTED["primary"]}))
    assert not isinstance(agent, RouterAgent)
    assert agent.run(AgentInput(text="compare")).content.startswith("light:")


def test_fallback_wraps_every_route():
    from semente.backends.base import FallbackAgent

    models = {**ROUTED, "fallback": {"provider": "fake", "id": "backup"}}
    agent = build_agent(DomainSpec(name="t"), manifest(models))
    assert all(isinstance(a, FallbackAgent) for a in agent.routes.values())


def test_evaluator_needing_missing_route_fails_at_build():
    models = {
        "primary": ROUTED["primary"],
        "routes": {"deep": {"provider": "fake", "id": "big"}},
        "router": {"evaluator": "heuristic"},  # default route name is "heavy"
    }
    with pytest.raises(ValueError, match=r"models\.router.*\['heavy'\]"):
        build_agent(DomainSpec(name="t"), manifest(models))


def test_unknown_evaluator_fails_at_build():
    models = {**ROUTED, "router": {"evaluator": "nope"}}
    with pytest.raises(ValueError, match="unknown complexity evaluator 'nope'"):
        build_agent(DomainSpec(name="t"), manifest(models))


def test_bad_evaluator_options_fail_at_build():
    models = {**ROUTED, "router": {"options": {"bogus": 1}}}
    with pytest.raises(ValueError, match=r"models\.router\.options"):
        build_agent(DomainSpec(name="t"), manifest(models))


def test_route_with_unknown_provider_names_its_key():
    models = {**ROUTED, "routes": {"heavy": {"provider": "nope", "id": "x"}}}
    with pytest.raises(ValueError, match=r"models\.routes\.heavy"):
        build_agent(DomainSpec(name="t"), manifest(models))


def test_async_routing_end_to_end():
    import asyncio

    agent = build_agent(DomainSpec(name="t"), manifest(ROUTED))
    out = asyncio.run(agent.arun(AgentInput(text="x" * 600)))
    assert out.content.startswith("big:") and out.metrics["route"] == "heavy"
