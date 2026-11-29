"""Engine-neutral context passed to domain tools and instruction callables.

A structural Protocol: the engine's RunContext satisfies it by duck typing, so
no wrapping or conversion happens at runtime. Declares only what domains use.
"""

from __future__ import annotations

from typing import Any, Protocol

from semente.tools.types import Input


class Context(Protocol):
    """What a domain tool may access on the run context.

    The engine (Agno) injects its own RunContext, which structurally satisfies
    this protocol. Domains type-hint against ``Context`` and never import the
    engine.

    ``input`` is the complete run input (text, media, files, and GeoInput) and
    is populated for every tool execution. Tools that prefer direct injection
    can also declare a reserved ``run_input: Input`` parameter.
    """

    session_state: dict[str, Any]
    user_id: str | None
    messages: Any
    input: Input
