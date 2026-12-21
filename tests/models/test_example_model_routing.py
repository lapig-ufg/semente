"""examples/model-routing runs end to end with no network: custom provider + custom evaluator."""

import asyncio
import importlib.util
import sys
from pathlib import Path

import pytest

from semente.agents.build_agent import build_agent
from semente.backends.base import AgentInput
from semente.manifest import Manifest
from semente.models import RouterAgent

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "model-routing"


@pytest.fixture
def example():
    name = "model_routing_example_domain"
    spec = importlib.util.spec_from_file_location(
        name, EXAMPLE / "domain" / "__init__.py", submodule_search_locations=[str(EXAMPLE / "domain")]
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
        yield module, Manifest.load(EXAMPLE / "semente.yaml")
    finally:
        sys.modules.pop(name, None)


def test_light_and_heavy_turns_hit_different_models(example):
    module, manifest = example
    agent = build_agent(module.domain_spec, manifest)
    assert isinstance(agent, RouterAgent)

    light = agent.run(AgentInput(text="Hi there"))
    assert light.content == "[light] Hi there"
    assert (light.metrics["route"], light.metrics["route_model"]) == ("primary", "echo/light")

    heavy = agent.run(AgentInput(text="Compare these two plans"))
    assert heavy.content == "[heavy] Compare these two plans"
    assert (heavy.metrics["route"], heavy.metrics["route_model"]) == ("heavy", "echo/heavy")


def test_custom_evaluator_keyword_and_length(example):
    module, manifest = example
    agent = build_agent(module.domain_spec, manifest)
    assert agent.run(AgentInput(text="Preciso de um zoneamento")).metrics["route"] == "heavy"
    assert agent.run(AgentInput(text="x" * 199)).metrics["route"] == "primary"
    assert agent.run(AgentInput(text="x" * 200)).metrics["route"] == "heavy"


def test_async_turn(example):
    module, manifest = example
    agent = build_agent(module.domain_spec, manifest)
    turn = asyncio.run(agent.arun(AgentInput(text="Analyze the data")))
    assert turn.metrics["route"] == "heavy" and turn.content.startswith("[heavy]")
