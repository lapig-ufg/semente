import sys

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


def test_get_harness_registers_providers_and_bypasses_cache(monkeypatch):
    import semente.core.harness as harness_module
    from semente.models import get_provider

    calls = []

    def fake_build(path=None, *, gates=None, providers=None):
        from semente.models import register_providers

        register_providers(providers)
        calls.append(providers)
        return object()

    monkeypatch.setattr(harness_module, "build_harness", fake_build)
    monkeypatch.setattr(harness_module, "_harness_cache", object())
    got = harness_module.get_harness("x.yaml", providers=[FakeModelProvider])
    assert calls == [[FakeModelProvider]]
    assert isinstance(get_provider("fake"), FakeModelProvider)
    assert got is not harness_module._harness_cache


def test_build_app_registers_providers_before_harness(tmp_path, monkeypatch):
    import yaml
    from types import SimpleNamespace

    import semente.core.harness as harness_module
    from semente.build import build_app
    from semente.models import get_provider

    seen = {}

    def fake_get_harness(path, *, gates=None):
        seen["registered"] = get_provider("fake")
        from semente.gates.base import GateChain

        return SimpleNamespace(
            name="t",
            store=None,
            domain_spec=SimpleNamespace(channels=[], interfaces=[]),
            gates=GateChain([]),
        )

    monkeypatch.setattr(harness_module, "get_harness", fake_get_harness)
    path = tmp_path / "semente.yaml"
    path.write_text(yaml.safe_dump({"name": "t", "channels": ["streamlit"]}), encoding="utf-8")
    build_app(path, providers=[FakeModelProvider])
    assert isinstance(seen["registered"], FakeModelProvider)


def test_build_harness_real_uses_custom_provider(tmp_path, monkeypatch):
    import yaml

    import semente.core.harness as harness_module

    path = tmp_path / "semente.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "name": "t",
                "engine": "bare",
                "domain_module": "wiring_domain",
                "models": {"primary": {"provider": "fake", "id": "light"}},
            }
        ),
        encoding="utf-8",
    )
    pkg = tmp_path / "wiring_domain"
    pkg.mkdir()
    (pkg / "__init__.py").write_text(
        "from semente.domain import DomainSpec\ndomain_spec = DomainSpec(name='t')\n"
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "wiring_domain", raising=False)
    try:
        h = harness_module.build_harness(str(path), providers=[FakeModelProvider])
        assert h.agent.run(AgentInput(text="ola")).content == "canned:light:ola"
    finally:
        sys.modules.pop("wiring_domain", None)


def test_env_fallback_error_does_not_point_at_a_manifest_block(monkeypatch):
    from semente.configs.config import config

    monkeypatch.setattr(config, "FALLBACK_MODEL_PROVIDER", "ollama")
    monkeypatch.setattr(config, "FALLBACK_MODEL_ID", "gemma")
    # No models.fallback in the manifest: the value comes from the environment.
    with pytest.raises(ValueError) as exc:
        build_agent(DomainSpec(name="t"), Manifest(name="t", engine="bare"))
    msg = str(exc.value)
    assert "from env FALLBACK_MODEL_PROVIDER" in msg and "does not support engine 'bare'" in msg
    assert "models.fallback" not in msg


def test_manifest_fallback_error_still_names_the_manifest_key():
    manifest = Manifest(name="t", engine="bare", models={"fallback": {"provider": "ollama", "id": "g"}})
    with pytest.raises(ValueError, match=r"^models\.fallback:"):
        build_agent(DomainSpec(name="t"), manifest)
