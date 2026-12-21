"""Light vs heavy model routing end to end, offline: no LLM, no network, no API key.

    cd examples/model-routing && python demo.py

Builds the agent from semente.yaml and sends a few turns. The reply is prefixed with the model that
answered, and ``turn.metrics["route"]`` shows the route the evaluator picked.
"""

import asyncio
from pathlib import Path

from semente.agents.build_agent import build_agent
from semente.backends.base import AgentInput
from semente.manifest import Manifest

import domain  # noqa: F401  (registers the echo provider and the keyword_or_long evaluator)

TURNS = [
    "Hi, how are you?",
    "Compare these two pasture rotation plans step by step",
    "Preciso de um zoneamento da fazenda",
    "x" * 250,
]


def main() -> None:
    manifest = Manifest.load(Path(__file__).parent / "semente.yaml")
    agent = build_agent(domain.domain_spec, manifest)
    print(f"agent model label: {agent.model}\n")
    for text in TURNS:
        turn = agent.run(AgentInput(text=text))
        shown = text if len(text) < 60 else f"{text[:20]}... ({len(text)} chars)"
        print(f"{shown!r}\n  -> route={turn.metrics['route']} model={turn.metrics['route_model']}")
        print(f"  -> reply: {turn.content[:60]!r}")
    turn = asyncio.run(agent.arun(AgentInput(text="Analyze the soil data")))
    print(f"\nasync: route={turn.metrics['route']} reply={turn.content!r}")


if __name__ == "__main__":
    main()
