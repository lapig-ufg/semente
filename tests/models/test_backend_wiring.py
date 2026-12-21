import pytest

from semente.agents.build_agent import build_agent
from semente.backends.base import AgentInput, AgentSpec, ModelSpec
from semente.backends.bare import BareBackend
from semente.backends.bare.providers import GeminiProvider, Provider
from semente.backends.bare.providers.base import GenerateResult
from semente.domain import DomainSpec
from semente.manifest import Manifest
from semente.models import ModelProvider, register_provider


class _CannedProvider(Provider):
    name = "canned"

    def __init__(self, model_id):
        self.model_id = model_id

    def generate(self, system, message=None, model_id=None, tools=None, history=None, media=None):
        last = (history or [{}])[-1].get("content") if history else message
        return GenerateResult(text=f"canned:{self.model_id}:{last}")

    def user_turn(self, message, media=None):
        return {"role": "user", "content": message}

    def tool_results_turn(self, outputs):
        return []


class FakeModelProvider(ModelProvider):
    name = "fake"

    def for_bare(self, spec):
        return _CannedProvider(spec.model_id)


def _spec(model):
    return AgentSpec(name="t", instructions=lambda ctx: "sys", model=model)


def test_bare_builds_through_registered_provider():
    register_provider(FakeModelProvider)
    agent = BareBackend().build_agent(_spec(ModelSpec("fake", "m1")))
    turn = agent.run(AgentInput(text="hi"))
    assert turn.content == "canned:m1:hi"


def test_bare_without_model_keeps_gemini_default():
    agent = BareBackend().build_agent(_spec(None))
    assert isinstance(agent.provider, GeminiProvider)


def test_build_agent_unknown_provider_names_manifest_key():
    manifest = Manifest(name="t", engine="bare", models={"primary": {"provider": "nope", "id": "x"}})
    with pytest.raises(ValueError, match=r"models\.primary") as exc:
        build_agent(DomainSpec(name="t"), manifest)
    assert "nope" in str(exc.value)


def test_build_agent_unsupported_engine_names_manifest_key():
    manifest = Manifest(name="t", engine="bare", models={"primary": {"provider": "ollama", "id": "x"}})
    with pytest.raises(ValueError, match=r"models\.primary.*does not support engine 'bare'"):
        build_agent(DomainSpec(name="t"), manifest)


def test_build_agent_custom_provider_end_to_end():
    register_provider(FakeModelProvider)
    manifest = Manifest(name="t", engine="bare", models={"primary": {"provider": "fake", "id": "big"}})
    agent = build_agent(DomainSpec(name="t"), manifest)
    assert agent.run(AgentInput(text="yo")).content.startswith("canned:big")
