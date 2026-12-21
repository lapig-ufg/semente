import sys
import types

import pytest

from semente.backends.base import ModelSpec
from semente.models import (
    GoogleProvider,
    ModelProvider,
    OllamaProvider,
    UnsupportedEngineError,
)


class Recorder(ModelProvider):
    name = "rec"

    def for_agno(self, spec):
        return ("agno", spec.model_id)

    def for_bare(self, spec):
        return ("bare", spec.model_id)

    def for_adk(self, spec):
        return ("adk", spec.model_id)


def test_build_dispatches_to_engine_hook():
    spec = ModelSpec("rec", "m")
    p = Recorder()
    assert p.build("agno", spec) == ("agno", "m")
    assert p.build("bare", spec) == ("bare", "m")
    assert p.build("adk", spec) == ("adk", "m")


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
