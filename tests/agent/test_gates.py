"""End-to-end gate execution in the harness (no engine, no network)."""

from semente.core.harness import Harness
from semente.core.types import StepOutput
from semente.gates import Gate, GateChain, GateContext, GatePhase, GateResult
from semente.manifest import Manifest


class _FakeAgent:
    name = "fake"
    model = "fake-model"

    def __init__(self, output: StepOutput | None = None):
        self.seen = None
        self.output = output or StepOutput(content="agent reply")

    def run(self, agent_input):
        self.seen = agent_input
        return self.output


class _BlockingGate(Gate):
    name = "blocking"
    phases = (GatePhase.INPUT,)

    def evaluate(self, context: GateContext) -> GateResult:
        if "blocked" in context.text:
            return GateResult(text=context.text, blocked=True, response="gate refusal")
        return GateResult(text=context.text)


class _PrefixGate(Gate):
    name = "prefix"
    phases = (GatePhase.INPUT,)

    def evaluate(self, context: GateContext) -> GateResult:
        return GateResult(text=f"[prefix] {context.text}")


class _OutputGate(Gate):
    name = "output"
    phases = (GatePhase.OUTPUT,)

    def evaluate(self, context: GateContext) -> GateResult:
        return GateResult(text="gated reply")


class _OutputBlockGate(Gate):
    name = "output-block"
    phases = (GatePhase.OUTPUT,)

    def evaluate(self, context: GateContext) -> GateResult:
        return GateResult(text=context.text, blocked=True, response="refused output")


def _harness(gates, agent=None) -> Harness:
    harness = Harness(
        agent=agent or _FakeAgent(),
        welcoming_agent=object(),
        manifest=Manifest(name="test-app"),
        gates=GateChain(gates),
    )
    # Keep the test focused on the gate seam: skip the surrounding pipeline.
    harness._needs_onboarding = lambda state, user_id: False
    harness._summarize_conversation = lambda *args, **kwargs: None
    harness._interaction_assessment_enabled = lambda: False
    harness._finalize_output = lambda response, user_id: response
    harness._finalize_pending_history = lambda *args, **kwargs: None
    return harness


def test_input_gate_can_block_the_turn():
    agent = _FakeAgent()
    harness = _harness([_BlockingGate()], agent=agent)

    result = harness.run(user_id="u", session_id="s", input="blocked request")

    assert result.content == "gate refusal"
    assert agent.seen is None


def test_input_gate_can_rewrite_the_text_seen_by_the_agent():
    agent = _FakeAgent()
    harness = _harness([_PrefixGate()], agent=agent)

    harness.run(user_id="u", session_id="s", input="hello")

    assert agent.seen is not None
    assert "[prefix] hello" in agent.seen.text


def test_output_gate_rewrites_the_final_reply():
    harness = _harness([_OutputGate()])

    result = harness.run(user_id="u", session_id="s", input="hi")

    assert result.content == "gated reply"


def test_output_gate_block_clears_media():
    output = StepOutput(
        content="secret reply",
        images=[object()],
        videos=[object()],
        audio=[object()],
        files=[object()],
    )
    harness = _harness([_OutputBlockGate()], agent=_FakeAgent(output))

    result = harness.run(user_id="u", session_id="s", input="hi")

    assert result.content == "refused output"
    assert result.images == []
    assert result.videos == []
    assert result.audio == []
    assert result.files == []
