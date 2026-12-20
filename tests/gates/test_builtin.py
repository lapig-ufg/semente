"""Tests of the built-in max-length gate."""

from semente.gates import GateContext, GatePhase
from semente.gates.budget import MaxLengthGate


def _context(text):
    return GateContext(phase=GatePhase.INPUT, text=text)


def test_short_text_passes():
    gate = MaxLengthGate(max_chars=5)
    result = gate.evaluate(_context("hello"))
    assert result.blocked is False
    assert result.text == "hello"


def test_long_text_blocks_with_default_response():
    gate = MaxLengthGate(max_chars=5)
    result = gate.evaluate(_context("toolong"))
    assert result.blocked is True
    assert "5" in result.response


def test_custom_response_is_used():
    gate = MaxLengthGate(max_chars=5, response="no")
    result = gate.evaluate(_context("toolong"))
    assert result.blocked is True
    assert result.response == "no"
