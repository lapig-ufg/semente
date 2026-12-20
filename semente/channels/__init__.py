"""Channels — the I/O edge between the world and the harness.

A channel adapter owns transport details (payload shape, signatures, media
download, rate limits, identity) and normalizes them into one harness input
event. The harness core must never depend on a WhatsApp or Discord payload.

Categories:

- ``messaging/`` — human messaging surfaces (WhatsApp; other adapters when
  there is a use case).
- ``ui/`` — local/dev UIs (Streamlit).
- ``events/`` — queues, webhooks, sockets, terminal/IDE sessions (reserved).

Agent-facing contracts live in :mod:`semente.interfaces`; governance lives in
:mod:`semente.gates`.
"""
