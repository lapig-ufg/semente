"""Compatibility shim — guardrails moved to ``semente.gates.policy.guardrails``.

The canonical home is :mod:`semente.gates.policy.guardrails`. This package
keeps the old ``semente.guardrails`` import path working for apps written
before the interfaces/channels/gates split. New code should import from the
canonical path.
"""

from semente.gates.policy.guardrails import (
    CardGuardrail,
    EmailGuardrail,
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
    "EmailGuardrail",
    "CardGuardrail",
    "set_active_chain",
    "active_chain",
    "redact_text",
    "mask_text",
    "sanitize_json",
]
