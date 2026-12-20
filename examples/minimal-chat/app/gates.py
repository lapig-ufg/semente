"""Example gate — block messages that exceed a length limit.

A gate is app governance, not transport: it runs inside the harness before
the guardrail chain (INPUT) and can rewrite the text or block the turn.
"""

from semente.gates import Gate, GateContext, GatePhase, GateResult


class MaxLengthGate(Gate):
    """Refuse input longer than ``max_chars`` characters."""

    name = "max-length"
    phases = (GatePhase.INPUT,)

    def __init__(self, max_chars: int = 280) -> None:
        self.max_chars = max_chars

    def evaluate(self, context: GateContext) -> GateResult:
        if len(context.text) > self.max_chars:
            return GateResult(
                text=context.text,
                blocked=True,
                response=(
                    f"Message too long ({len(context.text)} characters). "
                    f"Please keep it under {self.max_chars}."
                ),
            )
        return GateResult(text=context.text)
