"""The 'LLM-based evaluator' example in the docs (EN and PT) runs as written and falls back on bad judges."""

import asyncio
import re
from pathlib import Path

import pytest

from semente.backends.base import AgentInput
from semente.backends.bare.providers import GenerateResult, Provider
from semente.backends.registry import set_engine
from semente.models import ModelProvider, RoutingContext, get_evaluator, register_provider
from semente.models import routing

DOCS = Path(__file__).resolve().parents[2] / "docs"


class Judge(Provider):
    name = "judge"

    def generate(self, system, message=None, model_id=None, tools=None, history=None, media=None):
        text = history[-1]["content"] if history else message
        if text.startswith("raise"):
            raise RuntimeError("judge down")
        if text.startswith("error-payload"):
            return GenerateResult(text='{"error": "quota exceeded"}')
        if text.startswith("chatty"):
            return GenerateResult(text="I think this is a heavy request, probably")
        return GenerateResult(text="Heavy." if len(text) > 10 else "primary")


class JudgeProvider(ModelProvider):
    name = "judge"

    def for_bare(self, spec):
        return Judge()


@pytest.fixture(autouse=True)
def _env():
    saved = dict(routing._evaluators)
    register_provider(JudgeProvider)
    set_engine("bare")
    yield
    set_engine(None)
    routing._evaluators.clear()
    routing._evaluators.update(saved)


def snippet(md):
    text = (DOCS / md).read_text(encoding="utf-8")
    start = text.rindex("```python\n", 0, text.index("from semente.async_utils import arun_agent")) + len("```python\n")
    return text[start : text.index("```", start)]


@pytest.mark.parametrize("md", ["guide/models.md", "pt/guide/models.md"])
def test_docs_example_routes_and_falls_back(md):
    exec(snippet(md), {})
    llm = get_evaluator("llm", provider="judge", id="j")

    def both(text):
        ctx = RoutingContext.from_input(AgentInput(text=text))
        return llm.evaluate(ctx), asyncio.run(llm.aevaluate(ctx))

    assert both("hi") == ("primary", "primary")  # the judge answered
    assert both("a much longer question") == ("heavy", "heavy")  # "Heavy." is accepted
    # Failures: the heuristic decides. These texts contain the heavy keyword "analise", so a silent
    # "primary" (the old behavior on an error payload) would be wrong here.
    assert both("raise: analise") == ("heavy", "heavy")
    assert both("error-payload: analise") == ("heavy", "heavy")
    assert both("chatty: analise") == ("heavy", "heavy")
    assert both("raise: hello") == ("primary", "primary")  # and the heuristic can say primary too
