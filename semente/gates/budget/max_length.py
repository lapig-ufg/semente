"""Built-in budget gate: refuse input longer than a character limit.

Enabled by name from the manifest (``gates: [max-length]``) or passed as an
instance to ``build_app(gates=[...])`` to customize the limit.
"""

from __future__ import annotations

from semente.gates.base import Gate, GateContext, GatePhase, GateResult


class MaxLengthGate(Gate):
    """Block INPUT longer than ``max_chars`` characters."""

    name = "max-length"
    phases = (GatePhase.INPUT,)

    def __init__(self, max_chars: int = 280, response: str | None = None) -> None:
        self.max_chars = int(max_chars)
        self.response = response

    def evaluate(self, context: GateContext) -> GateResult:
        if len(context.text) > self.max_chars:
            response = self.response or (
                f"Message too long ({len(context.text)} characters). "
                f"Please keep it under {self.max_chars}."
            )
            return GateResult(text=context.text, blocked=True, response=response)
        return GateResult(text=context.text)
