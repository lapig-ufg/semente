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
    )

The manifest (``channels:``/``interfaces:``/``gates:``) and the app's
``DomainSpec`` only enable/disable the registered names; they never create
components. An empty list means "no restriction" for that layer; when both
layers list names, a component must be enabled in both.

With no explicit lists, the built-in defaults selected by the manifest are
used, preserving the previous behavior.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from semente.components import select_enabled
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


def _default_channels(manifest: Any) -> list[Any]:
    """Built-in channels selected by the manifest (only when no list is passed)."""
    from semente.channels.messaging.whatsapp import Whatsapp

    builtins = {"whatsapp": Whatsapp}
    channels = []
    for name in dict.fromkeys(manifest.channels):
        factory = builtins.get(name)
        if factory is not None:
            channels.append(factory())
        elif name != "streamlit":
            log_warning(
                f"channel '{name}' has no built-in implementation; "
                "register it with build_app(channels=[...])"
            )
    return channels


def _default_interfaces(manifest: Any) -> list[Any]:
    """Built-in interfaces selected by the manifest (only when no list is passed)."""
    from semente.interfaces.agents.a2a import A2A

    builtins = {"a2a": A2A}
    interfaces = []
    for name in dict.fromkeys(manifest.interfaces):
        factory = builtins.get(name)
        if factory is not None:
            interfaces.append(factory())
        else:
            log_warning(
                f"interface '{name}' has no built-in implementation; "
                "register it with build_app(interfaces=[...])"
            )
    return interfaces


def build_app(
    manifest_path: str | Path | None = None,
    *,
    channels: Sequence["Channel"] | None = None,
    interfaces: Sequence["Interface"] | None = None,
    gates: Sequence[Any] | None = None,
) -> Any:
    """Build the ASGI app for the app described by ``semente.yaml``.

    Args:
        manifest_path: Path to ``semente.yaml``. Defaults to the
            ``SEMENTE_MANIFEST`` env var or ``semente.yaml`` in the cwd.
        channels: Registered channel instances. ``None`` uses the built-in
            defaults selected by the manifest; ``[]`` mounts none.
        interfaces: Registered interface instances. Same semantics.
        gates: Registered gate instances/classes handed to the harness. Same
            semantics (``None`` = no explicit gates).

    Returns:
        The FastAPI/ASGI app; serve with uvicorn.
    """
    from fastapi import FastAPI

    from semente.channels.base import Channel
    from semente.core.harness import get_harness
    from semente.interfaces.base import Interface
    from semente.manifest import Manifest

    path = manifest_path or os.getenv("SEMENTE_MANIFEST", "semente.yaml")
    manifest = Manifest.load(path)
    harness = get_harness(path, gates=gates)
    domain_spec = getattr(harness, "domain_spec", None)

    registered_channels = (
        _default_channels(manifest) if channels is None else _validate(channels, Channel, "channels")
    )
    registered_interfaces = (
        _default_interfaces(manifest)
        if interfaces is None
        else _validate(interfaces, Interface, "interfaces")
    )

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

    app = FastAPI(title=manifest.name)
    mounted_channels = []
    for channel in registered_channels:
        if channel.type not in enabled_channels:
            log_debug(f"channel registered but disabled: {channel.type}")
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
        f"channels={','.join(mounted_channels) or 'none'} "
        f"interfaces={','.join(mounted_interfaces) or 'none'} "
        f"gates={','.join(harness.gates.names) or 'none'}"
    )
    log_debug(f"build_app manifest={path}")
    return app
