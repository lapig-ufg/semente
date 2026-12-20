"""Gates — governance of the loop, where the harness pauses or transforms state.

The contract is :class:`semente.gates.base.Gate`; instances are registered by
``build_app(gates=[...])`` (or ``get_harness(gates=...)``) and enabled by name
in the manifest/DomainSpec. ``GateChain`` runs them in list order. The built-in
``max-length`` gate lives under ``budget/`` and is imported by name.

Categories:

- ``permission/`` — human-in-the-loop approvals (tool calls, outbound actions).
- ``policy/`` — safety policy: guardrails/PII, prompt injection, DLP, peers.
- ``quality/`` — eval gates: schema validation, grounding, regression checks.
- ``budget/`` — turn/token/cost ceilings and network/filesystem sandbox.

Gates are distinct from *interfaces* (contracts) and *channels* (transports).
The onboarding/terms decision still lives inside the harness today; it is a
candidate to move here.
"""

from semente.gates.base import Gate, GateChain, GateContext, GatePhase, GateResult

__all__ = [
    "Gate",
    "GateChain",
    "GateContext",
    "GatePhase",
    "GateResult",
]
