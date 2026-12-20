"""The channel contract — how an app plugs a transport into Semente.

A channel owns one transport edge (HTTP webhook, queue, socket, local UI
adapter) and turns external events into harness turns. It is the only place
that knows a platform payload; request handlers call
``await harness.arun(user_id=..., session_id=..., input=..., channel=self.type)``
and format the reply.

Registering one::

    from semente.channels import Channel

    class MyChannel(Channel):
        type = "my-channel"

        def mount(self, app, *, harness, manifest):
            @app.post("/my-channel")
            async def receive(payload: dict):
                result = await harness.arun(
                    user_id=payload["user_id"],
                    session_id=payload["user_id"],
                    input=payload["message"],
                    channel=self.type,
                )
                return {"content": result.content}

    app = build_app("semente.yaml", channels=[MyChannel()])

The component is registered by ``build_app``; the manifest (``channels:``) and
the app's ``DomainSpec.channels`` only enable/disable its name. A registered
channel that is not enabled is inert.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from fastapi import FastAPI

    from semente.core.harness import Harness
    from semente.manifest import Manifest


class Channel(ABC):
    """A transport edge mounted on the ASGI app."""

    type: ClassVar[str]

    @abstractmethod
    def mount(self, app: "FastAPI", *, harness: "Harness", manifest: "Manifest") -> None:
        """Register this channel's routes/handlers on ``app``.

        ``harness`` is already built and bound to the manifest's domain; keep a
        reference in the request closures. ``manifest`` exposes app-level
        configuration (name, features, component toggles).
        """
