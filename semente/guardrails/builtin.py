"""Compatibility shim — see :mod:`semente.gates.policy.guardrails.builtin`."""

from semente.gates.policy.guardrails.builtin import (
    CardGuardrail,
    EmailGuardrail,
)

__all__ = ["EmailGuardrail", "CardGuardrail"]
