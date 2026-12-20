"""Channels — the I/O edge between the world and the harness.

A channel adapter owns transport details (payload shape, signatures, media
download, rate limits, identity) and normalizes them into one harness input
event. The harness core must never depend on a WhatsApp or Discord payload.

The contract is :class:`semente.channels.base.Channel`; instances are
registered by ``build_app(channels=[...])`` and enabled by name in the
manifest/DomainSpec.

Categories:

- ``messaging/`` — human messaging surfaces (WhatsApp; other adapters when
  there is a use case).
- ``ui/`` — local/dev UIs (Streamlit).
- ``events/`` — queues, webhooks, sockets, terminal/IDE sessions (reserved).

Agent-facing contracts live in :mod:`semente.interfaces`; governance lives in
:mod:`semente.gates`.
"""

from semente.channels.base import Channel

__all__ = ["Channel"]
