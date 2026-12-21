"""Assemble a Semente application from a manifest and registered components.

``build_app`` is the programmatic entry point: it loads the manifest, builds
the harness (agents + gates), mounts the registered channels and interfaces on
a FastAPI app, and returns it.

Components are passed as parameters (instances)::

    from semente.build import build_app
    from semente.channels.messaging.whatsapp import Whatsapp
    from semente.interfaces.agents.a2a import A2A

    app = build_app(
        "semente.yaml",
        channels=[Whatsapp()],
        interfaces=[A2A()],
        gates=[MyGate()],
        providers=[MyProvider()],
    )

The manifest (``channels:``/``interfaces:``/``gates:``) and the app's
``DomainSpec`` only enable/disable the registered names; they never create
components. A manifest name with no explicit instance is imported lazily from
the built-in registry (``whatsapp``, ``a2a``); explicit instances win. Gates
have no built-ins yet, so pass gate instances in code. ``providers`` takes
:class:`~semente.models.ModelProvider` instances or classes, registered before
the agents are built so ``models.*.provider`` can name them (``google`` and
``ollama`` are built in). An empty list means
"no restriction" for that layer; when both layers list names, a component must
be enabled in both.

With no explicit lists, the built-in defaults selected by the manifest are
used, preserving the previous behavior.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from semente.components import select_enabled, with_builtins
from semente.logging import log_debug, log_info, log_warning

if TYPE_CHECKING:
    from semente.channels.base import Channel
    from semente.interfaces.base import Interface


def _validate(items: Sequence[Any], contract: type, kind: str) -> list[Any]:
    """Validate registered instances against their contract."""
    validated = []
    for item in items:
        if isinstance(item, type):
            raise TypeError(f"{kind}: pass an instance of {item.__name__}, not the class itself")
        if not isinstance(item, contract):
            raise TypeError(f"{kind}: {item!r} does not implement {contract.__name__}")
        if not isinstance(getattr(item, "type", ""), str) or not getattr(item, "type", ""):
            raise ValueError(f"{kind}: {item!r} must define a non-empty string `type`")
        validated.append(item)
    return validated


def build_app(
    manifest_path: str | Path | None = None,
    *,
    channels: Sequence["Channel"] | None = None,
    interfaces: Sequence["Interface"] | None = None,
    gates: Sequence[Any] | None = None,
    providers: Sequence[Any] | None = None,
) -> Any:
    """Build the ASGI app for the app described by ``semente.yaml``.

    Args:
        manifest_path: Path to ``semente.yaml``. Defaults to the
            ``SEMENTE_MANIFEST`` env var or ``semente.yaml`` in the cwd.
        channels: Explicit channel instances. Manifest names without an
            explicit instance are imported from the built-in registry.
        interfaces: Same semantics for interfaces.
        gates: Explicit gate instances/classes; same built-in fallback.
        providers: Model provider instances/classes to register (see
            ``semente.models``); registered before the harness is built.

    Returns:
        The FastAPI/ASGI app; serve with uvicorn.
    """
    from fastapi import FastAPI

    from semente import __version__
    from semente.channels.base import Channel
    from semente.core.harness import get_harness
    from semente.interfaces.base import Interface
    from semente.interfaces.harness import HarnessAPI
    from semente.manifest import Manifest

    path = manifest_path or os.getenv("SEMENTE_MANIFEST", "semente.yaml")
    manifest = Manifest.load(path)
    if providers is not None:
        from semente.models import register_providers

        register_providers(providers)
    # Resolve manifest-only gate names up front so a cached no-gate harness is
    # never reused for an app that enables gates.
    gate_instances = with_builtins("gates", list(gates or []), manifest.gates)
    harness = get_harness(path, gates=gate_instances if gate_instances else gates)
    domain_spec = getattr(harness, "domain_spec", None)

    explicit_channels = _validate(channels, Channel, "channels") if channels is not None else []
    explicit_interfaces = _validate(interfaces, Interface, "interfaces") if interfaces is not None else []

    registered_channels = with_builtins("channels", explicit_channels, manifest.channels)
    registered_interfaces = with_builtins("interfaces", explicit_interfaces, manifest.interfaces)

    enabled_channels = select_enabled(
        kind="channels",
        registered=[channel.type for channel in registered_channels],
        manifest_names=manifest.channels,
        domain_names=getattr(domain_spec, "channels", []),
        ignore_unknown=("streamlit",),
    )
    enabled_interfaces = select_enabled(
        kind="interfaces",
        registered=[iface.type for iface in registered_interfaces],
        manifest_names=manifest.interfaces,
        domain_names=getattr(domain_spec, "interfaces", []),
    )

    app = FastAPI(title=manifest.name, version=__version__)
    # The base API is always on: every instance exposes /v1.
    HarnessAPI().mount(app, harness=harness, manifest=manifest)

    mounted_channels = []
    for channel in registered_channels:
        if channel.type not in enabled_channels:
            log_debug(f"channel registered but disabled: {channel.type}")
            if getattr(channel, "location_source", None):
                log_warning(
                    f"channel {channel.type!r} has location_source={channel.location_source!r} but is not enabled "
                    f"(add {channel.type!r} to channels: in semente.yaml); the location pin setting is inert"
                )
            continue
        channel.mount(app, harness=harness, manifest=manifest)
        mounted_channels.append(channel.type)

    mounted_interfaces = []
    for iface in registered_interfaces:
        if iface.type not in enabled_interfaces:
            log_debug(f"interface registered but disabled: {iface.type}")
            continue
        iface.mount(app, harness=harness, manifest=manifest)
        mounted_interfaces.append(iface.type)

    log_info(
        f"app ready name={manifest.name} "
        f"api=v1 "
        f"channels={','.join(mounted_channels) or 'none'} "
        f"interfaces={','.join(mounted_interfaces) or 'none'} "
        f"gates={','.join(harness.gates.names) or 'none'}"
    )
    log_debug(f"build_app manifest={path}")
    return app
