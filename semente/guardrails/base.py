"""Compatibility shim — see :mod:`semente.gates.policy.guardrails.base`."""

from semente.gates.policy.guardrails.base import (
    GuardrailChain,
    GuardrailContext,
    GuardrailResult,
    InputGuardrail,
    RegexGuardrail,
    active_chain,
    mask_text,
    redact_text,
    sanitize_json,
    set_active_chain,
)

__all__ = [
    "InputGuardrail",
    "GuardrailContext",
    "GuardrailResult",
    "RegexGuardrail",
    "GuardrailChain",
    "set_active_chain",
    "active_chain",
    "redact_text",
    "mask_text",
    "sanitize_json",
]
