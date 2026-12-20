"""Agent-facing contracts — the vocabulary the model and orchestrator see.

An *interface* is a contract, not a transport:

- ``agents/`` — agent-to-agent contracts (A2A cards, capabilities, task status).
- ``tools/`` — tool exposure contracts (MCP, native function calling, SDKs).
- ``harness/`` — internal harness API (sessions, streaming, state snapshots).

The edges that carry messages live in :mod:`semente.channels`; the governance
that pauses or blocks the loop lives in :mod:`semente.gates`.
"""
