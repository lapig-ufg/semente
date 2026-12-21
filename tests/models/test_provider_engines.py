import sys
import types

import pytest

from semente.backends.base import ModelSpec
from semente.backends.bare.providers import GenerateResult, Provider
from semente.models import (
    GoogleProvider,
    ModelProvider,
    OllamaProvider,
    UnsupportedEngineError,
)


class _Stub(Provider):
    name = "stub"

    def __init__(self, model_id):
        self.model_id = model_id

    def generate(self, system, message=None, model_id=None, tools=None, history=None, media=None):
        return GenerateResult(text="")


class Recorder(ModelProvider):
    name = "rec"

    def for_agno(self, spec):
        return types.SimpleNamespace(engine="agno", model_id=spec.model_id)

    def for_bare(self, spec):
        return _Stub(spec.model_id)

    def for_adk(self, spec):
        return f"adk:{spec.model_id}"


def test_build_dispatches_to_engine_hook():
    spec = ModelSpec("rec", "m")
    p = Recorder()
    assert p.build("agno", spec).model_id == "m"
    assert p.build("bare", spec).model_id == "m"
    assert p.build("adk", spec) == "adk:m"


def test_unknown_engine_raises():
    with pytest.raises(UnsupportedEngineError, match="'nope'"):
        Recorder().build("nope", ModelSpec("rec", "m"))


def test_partial_provider_raises_for_missing_engine():
    class OnlyAgno(ModelProvider):
        name = "oa"

        def for_agno(self, spec):
            return 1

    with pytest.raises(UnsupportedEngineError) as exc:
        OnlyAgno().build("bare", ModelSpec("oa", "m"))
    assert "'oa'" in str(exc.value) and "'bare'" in str(exc.value)


def test_ollama_has_no_bare_or_adk():
    for engine in ("bare", "adk"):
        with pytest.raises(UnsupportedEngineError):
            OllamaProvider().build(engine, ModelSpec("ollama", "m"))


def test_google_adk_is_model_id():
    assert GoogleProvider().build("adk", ModelSpec("google", "gemini-x")) == "gemini-x"


def test_google_agno_builds_gemini():
    model = GoogleProvider().build("agno", ModelSpec("google", "gemini-x"))
    assert model.id == "gemini-x"
    assert model.temperature == 0.4


def test_ollama_agno_with_fake_module(monkeypatch):
    seen = {}

    class FakeOllama:
        def __init__(self, **kw):
            seen.update(kw)

    mod = types.ModuleType("agno.models.ollama")
    mod.Ollama = FakeOllama
    monkeypatch.setitem(sys.modules, "agno.models.ollama", mod)
    OllamaProvider().build("agno", ModelSpec("ollama", "gemma"))
    assert seen["id"] == "gemma"


@pytest.mark.parametrize("engine", ["agno", "bare", "adk"])
def test_hook_returning_none_is_a_clear_error(engine):
    class ReturnsNone(ModelProvider):
        name = "nada"

        def for_agno(self, spec):
            return None

        for_bare = for_adk = for_agno

    with pytest.raises(TypeError, match=rf"'nada'.*for_{engine} returned None"):
        ReturnsNone().build(engine, ModelSpec("nada", "m"))


@pytest.mark.parametrize("wrong", ["a string", 3, object()])
def test_for_bare_must_return_a_bare_provider(wrong):
    class Wrong(ModelProvider):
        name = "wrong"

        def for_bare(self, spec):
            return wrong

    with pytest.raises(TypeError, match=r"'wrong'.*for_bare must return a bare Provider"):
        Wrong().build("bare", ModelSpec("wrong", "m"))


def test_bad_for_bare_fails_at_agent_build_instead_of_calling_gemini():
    from semente.agents.build_agent import build_agent
    from semente.domain import DomainSpec
    from semente.manifest import Manifest
    from semente.models import register_provider

    class Wrong(ModelProvider):
        name = "wrong"

        def for_bare(self, spec):
            return "not a provider"

    register_provider(Wrong)
    manifest = Manifest(name="t", engine="bare", models={"primary": {"provider": "wrong", "id": "m"}})
    with pytest.raises(TypeError, match="for_bare must return a bare Provider"):
        build_agent(DomainSpec(name="t"), manifest)


@pytest.mark.parametrize("engine, wrong", [("agno", ""), ("agno", "gemini"), ("agno", 5), ("agno", [1]),
                                           ("adk", ""), ("adk", "  "), ("adk", 5), ("adk", {"a": 1})])
def test_clearly_invalid_agno_adk_models_are_rejected(engine, wrong):
    class Wrong(ModelProvider):
        name = "wrong"

        def for_agno(self, spec):
            return wrong

        for_adk = for_agno

    with pytest.raises(TypeError, match=rf"'wrong'.*for_{engine}"):
        Wrong().build(engine, ModelSpec("wrong", "m"))


def test_adk_string_and_object_models_are_accepted():
    class Fine(ModelProvider):
        name = "fine"

        def for_adk(self, spec):
            return spec.model_id

    assert Fine().build("adk", ModelSpec("fine", "gemini-x")) == "gemini-x"
    # An arbitrary object (e.g. an ADK BaseLlm) cannot be type-checked without importing ADK; it is accepted.
