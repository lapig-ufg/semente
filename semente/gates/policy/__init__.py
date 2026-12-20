"""Policy and safety gates.

Implemented here: ``guardrails/`` — the pluggable input-guardrail contract and
chain (PII redaction/blocking, shared by the pipeline, channel doors, media
text and persistence). Prompt-injection screening, outbound DLP and A2A peer
allowlists are not implemented yet.
"""
