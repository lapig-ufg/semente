"""Tests of the gate contract and chain."""

import pytest

from semente.gates import Gate, GateChain, GateContext, GatePhase, GateResult


class RecordingGate(Gate):
    """Records calls and optionally rewrites/blocks."""

    def __init__(self, name, phases=(GatePhase.INPUT,), *, prefix="", block=False):
        self.name = name
        self.phases = phases
        self.prefix = prefix
        self.block = block
        self.calls = 0

    def evaluate(self, context: GateContext) -> GateResult:
        self.calls += 1
        text = f"{self.prefix}{context.text}"
        if self.block:
            return GateResult(text=text, blocked=True, response="blocked")
        return GateResult(text=text)


def test_runs_only_gates_declared_for_the_phase():
    input_gate = RecordingGate("input")
    output_gate = RecordingGate("output", phases=(GatePhase.OUTPUT,))
    chain = GateChain([input_gate, output_gate])

    result = chain.run(GatePhase.INPUT, "hello")
    assert result.text == "hello"
    assert (input_gate.calls, output_gate.calls) == (1, 0)

    result = chain.run(GatePhase.OUTPUT, "bye")
    assert result.text == "bye"
    assert (input_gate.calls, output_gate.calls) == (1, 1)


def test_threads_text_through_gates_in_order():
    chain = GateChain([RecordingGate("a", prefix="a:"), RecordingGate("b", prefix="b:")])
    result = chain.run(GatePhase.INPUT, "x")
    assert result.text == "b:a:x"


def test_first_block_short_circuits_the_chain():
    first = RecordingGate("first", block=True)
    second = RecordingGate("second", prefix="never:")
    result = GateChain([first, second]).run(GatePhase.INPUT, "x")

    assert result.blocked is True
    assert result.response == "blocked"
    assert second.calls == 0


def test_default_phase_is_input():
    gate = RecordingGate("default")
    assert gate.phases == (GatePhase.INPUT,)
    assert GateChain([gate]).run(GatePhase.OUTPUT, "x").text == "x"
    assert gate.calls == 0


def test_accepts_string_phase_names():
    gate = RecordingGate("string-phase", phases=("output",))
    chain = GateChain([gate])
    assert chain.run(GatePhase.INPUT, "x").text == "x"
    assert gate.calls == 0
    assert chain.run(GatePhase.OUTPUT, "x").text == "x"
    assert gate.calls == 1


def test_accepts_gate_classes():
    class ZeroArgGate(Gate):
        name = "zero-arg"

        def evaluate(self, context):
            return GateResult(text=context.text)

    chain = GateChain([ZeroArgGate])
    assert chain.names == ["zero-arg"]
    assert chain.run(GatePhase.INPUT, "x").text == "x"
