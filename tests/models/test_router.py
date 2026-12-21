import asyncio

import pytest

import semente.models.router as router_module
from semente.backends.base import AgentInput, AgentTurn, FallbackAgent
from semente.models import ComplexityEvaluator, FixedEvaluator, RouterAgent


class Tag:
    def __init__(self, name, metrics=None, fail=False):
        self.name = name
        self.model = f"m-{name}"
        self.metrics = metrics
        self.fail = fail
        self.calls = []

    def run(self, input):
        self.calls.append("run")
        if self.fail:
            raise RuntimeError(f"{self.name} down")
        return AgentTurn(content=self.name, metrics=self.metrics)

    async def arun(self, input):
        self.calls.append("arun")
        if self.fail:
            raise RuntimeError(f"{self.name} down")
        return AgentTurn(content=self.name, metrics=self.metrics)


class ByLength(ComplexityEvaluator):
    name = "bylen"
    routes = ("heavy",)

    def evaluate(self, ctx):
        return "heavy" if len(ctx.text) > 5 else "primary"


def make(evaluator=None, **kw):
    routes = {"primary": Tag("light", **kw), "heavy": Tag("big")}
    return RouterAgent(routes, evaluator or ByLength()), routes


def test_routes_sync():
    r, routes = make()
    assert r.run(AgentInput(text="hi")).content == "light"
    out = r.run(AgentInput(text="a long message"))
    assert out.content == "big"
    assert out.metrics["route"] == "heavy" and out.metrics["route_model"] == "m-big"
    assert routes["heavy"].calls == ["run"]


def test_routes_async_uses_arun():
    r, routes = make()
    assert asyncio.run(r.arun(AgentInput(text="hi"))).content == "light"
    out = asyncio.run(r.arun(AgentInput(text="a long message")))
    assert out.content == "big" and out.metrics["route"] == "heavy"
    assert routes["heavy"].calls == ["arun"]


def test_preexisting_metrics_preserved():
    r, _ = make(metrics={"input_tokens": 7})
    out = r.run(AgentInput(text="hi"))
    assert out.metrics == {"input_tokens": 7, "route": "primary", "route_model": "m-light"}


def test_name_and_model_label():
    r, _ = make()
    assert r.name == "light"
    assert r.model == "router[primary=m-light,heavy=m-big]"


def test_evaluator_raising_falls_back_to_default_with_warning(monkeypatch):
    warnings = []
    monkeypatch.setattr(router_module, "log_warning", warnings.append)

    class Boom(ByLength):
        def evaluate(self, ctx):
            raise RuntimeError("kaboom")

    r, _ = make(Boom())
    assert r.run(AgentInput(text="a long message")).content == "light"
    assert asyncio.run(r.arun(AgentInput(text="a long message"))).content == "light"
    assert len(warnings) == 2 and "kaboom" in warnings[0]


def test_unknown_route_falls_back_with_warning(monkeypatch):
    warnings = []
    monkeypatch.setattr(router_module, "log_warning", warnings.append)
    r, _ = make(FixedEvaluator("ghost"))
    assert r.run(AgentInput(text="x")).content == "light"
    assert "ghost" in warnings[0] and "unknown route" in warnings[0]


def test_non_string_route_is_unknown(monkeypatch):
    monkeypatch.setattr(router_module, "log_warning", lambda m: None)

    class Weird(ByLength):
        def evaluate(self, ctx):
            return None

    r, _ = make(Weird())
    assert r.select(AgentInput(text="x")) == "primary"


def test_async_evaluator_override_is_used_by_arun():
    class AsyncOnly(ByLength):
        def evaluate(self, ctx):
            raise AssertionError("sync path must not be used by arun")

        async def aevaluate(self, ctx):
            await asyncio.sleep(0)
            return "heavy"

    r, _ = make(AsyncOnly())
    assert asyncio.run(r.arun(AgentInput(text="x"))).content == "big"


def test_default_must_be_in_routes():
    with pytest.raises(ValueError, match="default route"):
        RouterAgent({"heavy": Tag("big")}, ByLength())
    with pytest.raises(ValueError):
        RouterAgent({"primary": Tag("l")}, ByLength(), default="zzz")


def test_composes_with_fallback_agent():
    fb = Tag("backup")
    routes = {
        "primary": FallbackAgent(Tag("light"), fb),
        "heavy": FallbackAgent(Tag("big", fail=True), fb),
    }
    r = RouterAgent(routes, ByLength())
    out = r.run(AgentInput(text="a long message"))
    assert out.content == "backup" and out.metrics["route"] == "heavy"
    out = asyncio.run(r.arun(AgentInput(text="a long message")))
    assert out.content == "backup"


def test_engine_metrics_objects_become_dicts():
    class ObjMetrics:
        def to_dict(self):
            return {"input_tokens": 3}

    class Plain:
        pass

    for metrics, expected in [(ObjMetrics(), {"input_tokens": 3})]:
        r, _ = make(metrics=metrics)
        out = r.run(AgentInput(text="hi"))
        assert out.metrics == {**expected, "route": "primary", "route_model": "m-light"}
    r, _ = make(metrics=Plain())
    assert "engine_metrics" in r.run(AgentInput(text="hi")).metrics


def test_router_keeps_per_model_breakdown_for_the_debug_panel():
    from agno.metrics import ModelMetrics, RunMetrics

    from semente.channels.ui.streamlit.debug_helpers import extract_metrics

    run = RunMetrics()
    run.input_tokens, run.output_tokens, run.total_tokens = 5, 2, 7
    run.details = {"model": [ModelMetrics(id="gemini-x", provider="Gemini", input_tokens=5,
                                          output_tokens=2, total_tokens=7)]}
    direct = extract_metrics(run)

    r, _ = make(metrics=run)
    routed = r.run(AgentInput(text="hi")).metrics
    flat = extract_metrics(routed)
    assert flat["model_breakdowns"] == direct["model_breakdowns"]
    assert flat["model_breakdowns"][0]["model_id"] == "gemini-x"
    assert flat["model_breakdowns"][0]["input_tokens"] == 5
    assert flat["total_tokens"] == 7
