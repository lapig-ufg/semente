"""The gate contract — governance of the harness loop.

A gate inspects the turn at a named phase and may rewrite the text or block
the turn with a user-facing reply. Gates run in list order; the first
``blocked`` result wins and stops the chain.

    from semente.gates import Gate, GateContext, GateResult

    class MaxLengthGate(Gate):
        name = "max-length"
        phases = (GatePhase.INPUT,)

        def __init__(self, max_chars: int = 280):
            self.max_chars = max_chars

        def evaluate(self, context: GateContext) -> GateResult:
            if len(context.text) > self.max_chars:
                return GateResult(
                    text=context.text,
                    blocked=True,
                    response="Message too long.",
                )
            return GateResult(text=context.text)

    app = build_app("semente.yaml", gates=[MaxLengthGate(280)])

Gates are registered by ``build_app`` (or ``get_harness(gates=...)``); the
manifest (``gates:``) and the app's ``DomainSpec.gates`` only enable/disable
their names.

Phases: ``INPUT`` runs after input preprocessing and before the guardrail
chain; ``OUTPUT`` runs after the reply is assembled and before persistence.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, ClassVar

from semente.logging import log_debug, log_info


class GatePhase(str, Enum):
    """Where in the turn a gate runs."""

    INPUT = "input"
    OUTPUT = "output"


@dataclass
class GateContext:
    """What a gate may inspect at one phase.

    Attributes:
        phase: The phase currently running.
        text: The text as rewritten by the previous gates in the chain.
        session_state: The live session state (read-only usage recommended).
        user_id: Persistence coordinate, when known.
        channel: Channel label (``"whatsapp"``, ``"simple"``, ...), when known.
        metadata: Free-form extras for app-specific gates.
    """

    phase: GatePhase
    text: str
    session_state: dict | None = None
    user_id: str | None = None
    channel: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class GateResult:
    """What one gate (or the whole chain) decided about the text.

    Attributes:
        text: The (possibly rewritten) text handed to the next gate/stage.
        blocked: True refuses the turn; ``response`` is the user-facing reply.
        response: Reply when ``blocked``.
    """

    text: str
    blocked: bool = False
    response: str | None = None


class Gate(ABC):
    """The contract every gate implements."""

    name: ClassVar[str] = "gate"
    phases: ClassVar[tuple[GatePhase, ...]] = (GatePhase.INPUT,)

    @abstractmethod
    def evaluate(self, context: GateContext) -> GateResult: ...


class GateChain:
    """The registered gates, run in list order as one composite gate."""

    def __init__(self, gates: list | None = None):
        self.gates = [g() if isinstance(g, type) else g for g in (gates or [])]

    @property
    def enabled(self) -> bool:
        return bool(self.gates)

    @property
    def names(self) -> list[str]:
        return [gate.name for gate in self.gates]

    def run(
        self,
        phase: GatePhase,
        text: str,
        *,
        session_state: dict | None = None,
        user_id: str | None = None,
        channel: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> GateResult:
        """Run every gate declared for ``phase``; stop on the first block."""
        phase = GatePhase(phase)
        text = text or ""
        for gate in self.gates:
            declared = getattr(gate, "phases", (GatePhase.INPUT,))
            if isinstance(declared, (str, GatePhase)):
                declared = (declared,)
            declared = tuple(GatePhase(p) for p in declared)
            if phase not in declared:
                continue
            result = gate.evaluate(
                GateContext(
                    phase=phase,
                    text=text,
                    session_state=session_state,
                    user_id=user_id,
                    channel=channel,
                    metadata=dict(metadata or {}),
                )
            )
            if result is None:  # tolerant to pass-through gates
                log_debug(f"gate '{gate.name}': no result at {phase.value}")
                continue
            text = result.text
            if result.blocked:
                log_info(f"gate '{gate.name}': BLOCKED at {phase.value}")
                return GateResult(text=text, blocked=True, response=result.response)
            log_debug(f"gate '{gate.name}': clean at {phase.value}")
        return GateResult(text=text)
