"""The interface contract — inbound agent-facing surfaces.

An interface exposes the app to other agents or programs (A2A today). It is
mounted on the ASGI app like a channel, but its vocabulary is an agent
protocol, not a human transport. Outbound tool bridges (the MCP client that
wraps a remote A2A agent as a tool) are not interfaces in this sense.

Registering one::

    from semente.interfaces import Interface

    class MyInterface(Interface):
        type = "my-interface"

        def mount(self, app, *, harness, manifest):
            app.add_api_route("/my-interface", handler, methods=["POST"])

    app = build_app("semente.yaml", interfaces=[MyInterface()])

The component is registered by ``build_app``; the manifest (``interfaces:``)
and the app's ``DomainSpec.interfaces`` only enable/disable its name.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from fastapi import FastAPI

    from semente.core.harness import Harness
    from semente.manifest import Manifest


class Interface(ABC):
    """An agent-facing surface mounted on the ASGI app."""

    type: ClassVar[str]

    @abstractmethod
    def mount(self, app: "FastAPI", *, harness: "Harness", manifest: "Manifest") -> None:
        """Register this interface's routes/handlers on ``app``."""
