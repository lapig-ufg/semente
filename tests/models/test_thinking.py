import asyncio
import sys
import types

import pytest
from google.genai.types import Candidate, Content, GenerateContentResponse, Part

from semente.backends.agno.models import gemini_model, ollama_model
from semente.backends.base import ModelSpec
from semente.backends.bare.providers import GeminiProvider
from semente.models import GoogleProvider, OllamaProvider
from semente.models.thinking import gemini_thinking, ollama_think


def test_gemini_thinking_mapping():
    assert gemini_thinking(None) == (None, None)
    assert gemini_thinking("off") == (None, 0)
    assert gemini_thinking("high") == ("high", None)
    assert gemini_thinking(2048) == (None, 2048)
    assert gemini_thinking(0) == (None, 0)


def test_ollama_think_mapping():
    assert ollama_think(None) is None
    assert ollama_think("off") is False
    assert ollama_think(0) is False
    assert ollama_think("low") is True
    assert ollama_think(512) is True


def test_agno_gemini_thinking():
    assert gemini_model("m", "high").thinking_level == "high"
    off = gemini_model("m", "off")
    assert off.thinking_budget == 0 and off.thinking_level is None
    assert gemini_model("m", 1024).thinking_budget == 1024
    none = gemini_model("m")
    assert none.thinking_budget is None and none.thinking_level is None


def test_google_provider_passes_thinking_to_agno():
    model = GoogleProvider().build("agno", ModelSpec("google", "m", thinking="low"))
    assert model.thinking_level == "low"


@pytest.fixture
def fake_ollama(monkeypatch):
    seen = {}

    class FakeOllama:
        def __init__(self, **kw):
            seen.clear()
            seen.update(kw)

    mod = types.ModuleType("agno.models.ollama")
    mod.Ollama = FakeOllama
    monkeypatch.setitem(sys.modules, "agno.models.ollama", mod)
    return seen


def test_agno_ollama_think(fake_ollama):
    ollama_model("m", "high")
    assert fake_ollama["request_params"] == {"think": True}
    ollama_model("m", "off")
    assert fake_ollama["request_params"] == {"think": False}
    ollama_model("m", None)
    assert "request_params" not in fake_ollama
    OllamaProvider().build("agno", ModelSpec("ollama", "m", thinking=0))
    assert fake_ollama["request_params"] == {"think": False}


def _response(text="ok"):
    return GenerateContentResponse(
        candidates=[Candidate(content=Content(role="model", parts=[Part(text=text)]))]
    )


def _capture(provider, monkeypatch):
    captured = {}

    def sync(**kw):
        captured["config"] = kw["config"]
        return _response()

    async def asyn(**kw):
        captured["config"] = kw["config"]
        return _response()

    monkeypatch.setattr(provider._client.models, "generate_content", sync)
    monkeypatch.setattr(provider._client.aio.models, "generate_content", asyn)
    return captured


def test_bare_gemini_level_sync_and_async(monkeypatch):
    from google.genai.types import ThinkingLevel

    p = GeminiProvider(thinking="high")
    cap = _capture(p, monkeypatch)
    p.generate("sys", "hi")
    assert cap["config"].thinking_config.thinking_level == ThinkingLevel.HIGH
    assert cap["config"].system_instruction == "sys"
    cap.clear()
    asyncio.run(p.agenerate("sys", "hi"))
    assert cap["config"].thinking_config.thinking_level == ThinkingLevel.HIGH


def test_bare_gemini_budget_and_off(monkeypatch):
    p = GeminiProvider(thinking=2048)
    cap = _capture(p, monkeypatch)
    p.generate("", "hi")  # no system, no tools: the config is created for thinking
    assert cap["config"].thinking_config.thinking_budget == 2048
    p = GeminiProvider(thinking="off")
    cap = _capture(p, monkeypatch)
    p.generate("sys", "hi")
    assert cap["config"].thinking_config.thinking_budget == 0


def test_bare_gemini_none_leaves_config_untouched(monkeypatch):
    p = GeminiProvider()
    cap = _capture(p, monkeypatch)
    p.generate("sys", "hi")
    assert cap["config"].thinking_config is None
    cap.clear()
    p.generate("", "hi")
    assert cap["config"] is None
    cap.clear()
    asyncio.run(p.agenerate("", "hi"))
    assert cap["config"] is None


def test_google_provider_passes_thinking_to_bare():
    p = GoogleProvider().build("bare", ModelSpec("google", "m", thinking="medium"))
    assert p.thinking == "medium"
