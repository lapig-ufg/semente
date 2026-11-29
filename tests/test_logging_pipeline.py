"""Pipeline-level logging: turn correlation and the tool-call seam."""

import logging
from types import SimpleNamespace

import pytest

from semente.backends.base import AgentInput, AgentTurn
from semente.backends.bare import MyAgent
from semente.backends.bare.providers.base import GenerateResult
from semente.backends.toolkit import new_media_bag, run_tool
from semente.core.harness import Harness
from semente.logging import current_context
from semente.manifest import Manifest
from semente.tools import Input, tool


class FakeAgent:
    name = "fake-agent"
    model = "fake/model"

    def __init__(self, content="ok"):
        self.content = content
        self.context = None

    def run(self, agent_input):
        self.context = current_context()
        return AgentTurn(content=self.content)


def build_harness(agent=None) -> Harness:
    agent = agent or FakeAgent()
    manifest = Manifest(
        name="test",
        features={
            "onboarding": False,
            "summarization": False,
            "interaction-assessment": False,
            "guardrails": False,
            "tts": False,
        },
    )
    return Harness(agent=agent, welcoming_agent=agent, manifest=manifest, store=None)


def messages(caplog) -> list[str]:
    return [record.getMessage() for record in caplog.records]


def test_turn_logs_start_stages_and_end(caplog):
    agent = FakeAgent()
    harness = build_harness(agent)

    with caplog.at_level(logging.DEBUG, logger="semente"):
        output = harness.run(
            user_id="user-1",
            session_id="session-1",
            input="hello",
            channel="streamlit",
        )

    assert output.content == "ok"
    lines = messages(caplog)

    assert any(line.startswith("turn start") for line in lines)
    assert any("stage=load_session start" in line for line in lines)
    assert any(line.startswith("stage=invoke_agent ok in") for line in lines)
    assert any(line.startswith("turn done in") for line in lines)

    # The agent ran inside the bound run context (tag on every line).
    assert len(agent.context["run"]) == 8
    assert agent.context["channel"] == "streamlit"


def test_turn_failure_keeps_the_fallback_and_logs_the_cause(caplog):
    class BoomAgent(FakeAgent):
        def run(self, agent_input):
            raise RuntimeError("kaboom")

    harness = build_harness(BoomAgent())

    with caplog.at_level(logging.DEBUG, logger="semente"):
        output = harness.run(user_id="u", session_id="s", input="hi")

    assert "error" in output.content.lower()
    lines = messages(caplog)

    assert any(
        line.startswith("agent=fake-agent model=fake/model failed") for line in lines
    )
    assert any(line.startswith("turn done in") for line in lines)


@tool()
def echo(text: str) -> str:
    """Echo the given text."""
    return text


@tool()
def explode(text: str) -> str:
    """Always fails, to exercise the tool error path."""
    raise ValueError("bad input")


def run_one(tool_object, args):
    return run_tool(
        tool_object,
        args,
        SimpleNamespace(input=Input()),
        new_media_bag(),
    )


def test_tool_call_logs_args_and_result(caplog):
    with caplog.at_level(logging.DEBUG, logger="semente"):
        assert run_one(echo, {"text": "hello"}) == "hello"

    lines = messages(caplog)

    assert any(
        line.startswith("tool=echo start args=") and "hello" in line for line in lines
    )
    assert any(
        line.startswith("tool=echo ok in") and "result=hello" in line for line in lines
    )


def test_tool_failure_logs_tool_and_error(caplog):
    with caplog.at_level(logging.ERROR, logger="semente"):
        with pytest.raises(ValueError):
            run_one(explode, {"text": "boom"})

    record = caplog.records[-1]
    assert record.levelno == logging.ERROR
    assert "tool=explode failed" in record.getMessage()
    assert "ValueError" in record.getMessage()


class _Provider:
    """Minimal provider: one text round, no tool calls."""

    name = "fake"
    default_model = "fake-model"

    def generate(self, system, message=None, model_id=None, tools=None, history=None):
        return GenerateResult(text="answer")

    def user_turn(self, message, media=None):
        return {"role": "user", "content": message}

    def tool_results_turn(self, outputs):
        return []


def test_bare_agent_logs_start_round_and_done(caplog):
    agent = MyAgent(
        instructions="be helpful",
        provider=_Provider(),
        model_id="fake-model",
        name="UnitAgent",
    )

    with caplog.at_level(logging.DEBUG, logger="semente"):
        turn = agent.run(AgentInput(text="hi"))

    assert turn.content == "answer"
    lines = messages(caplog)

    assert any(line.startswith("agent=UnitAgent start") for line in lines)
    assert any(line.startswith("agent=UnitAgent round=1") for line in lines)
    assert any(line.startswith("agent=UnitAgent done in") for line in lines)


def test_bare_agent_failure_logs_the_traceback(caplog):
    class BoomProvider(_Provider):
        def generate(self, *args, **kwargs):
            raise RuntimeError("provider down")

    agent = MyAgent(
        instructions="be helpful",
        provider=BoomProvider(),
        model_id="fake-model",
        name="BoomAgent",
    )

    with caplog.at_level(logging.DEBUG, logger="semente"):
        with pytest.raises(RuntimeError):
            agent.run(AgentInput(text="hi"))

    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert errors
    assert errors[-1].exc_info is not None
    assert "agent=BoomAgent failed after" in errors[-1].getMessage()
