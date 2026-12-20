"""Enable/disable selection for registered channels, interfaces and gates.

Components are registered as instances (``build_app`` parameters, or
``get_harness(gates=...)``). The manifest and the app's ``DomainSpec`` only
carry names. An **empty** list means "no restriction" for that layer; when
both layers list names, a component must be enabled in both (intersection).
Names that are enabled but not registered are reported and ignored.

When a manifest name has no explicit instance, the built-in registry below is
used to import it lazily. Custom components still have to be passed in code.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterable

from semente.logging import log_debug, log_warning

# name -> "module:attr". Factories are instantiated on demand, so optional
# dependencies (FastAPI routers, gates) are only imported when enabled.
BUILTIN_COMPONENTS: dict[str, dict[str, str]] = {
    "channels": {
        "whatsapp": "semente.channels.messaging.whatsapp:Whatsapp",
    },
    "interfaces": {
        "a2a": "semente.interfaces.agents.a2a:A2A",
    },
    "gates": {
        "max-length": "semente.gates.budget.max_length:MaxLengthGate",
    },
}


def component_name(kind: str, item) -> str:
    """The registry name of a component (``type`` for surfaces, ``name`` for gates)."""
    if kind in ("channels", "interfaces"):
        return getattr(item, "type", "") or ""
    return getattr(item, "name", "") or ""


def import_builtin(kind: str, name: str):
    """Instantiate the built-in component named ``name``, or return ``None``."""
    target = BUILTIN_COMPONENTS.get(kind, {}).get(name)
    if not target:
        return None
    module_name, _, attr = target.partition(":")
    if not module_name or not attr:
        raise ValueError(f"invalid built-in {kind} entry for '{name}': {target!r}")
    module = importlib.import_module(module_name)
    return getattr(module, attr)()


def with_builtins(kind: str, explicit: Iterable | None, manifest_names: Iterable[str] | None) -> list:
    """Add built-in instances for manifest names not covered by ``explicit``.

    Explicit instances win: a manifest name already present is never imported
    twice. Unknown manifest names are left to :func:`select_enabled` to warn
    about (it knows which names are launcher-only or typos).
    """
    instances = list(explicit or [])
    present = {component_name(kind, item) for item in instances}
    present.discard("")
    for name in dict.fromkeys(str(name) for name in (manifest_names or []) if name):
        if name in present:
            continue
        builtin = import_builtin(kind, name)
        if builtin is None:
            continue
        instances.append(builtin)
        present.add(name)
        log_debug(f"{kind}: imported built-in '{name}'")
    return instances


def select_enabled(
    *,
    kind: str,
    registered: Iterable[str],
    manifest_names: Iterable[str] | None,
    domain_names: Iterable[str] | None,
    ignore_unknown: Iterable[str] = (),
) -> list[str]:
    """Return the registered names enabled by the manifest/domain layers."""
    names = list(dict.fromkeys(str(name) for name in registered if name))
    manifest = [str(name) for name in (manifest_names or []) if name]
    domain = [str(name) for name in (domain_names or []) if name]

    if manifest and domain:
        allowed = set(manifest) & set(domain)
    elif manifest or domain:
        allowed = set(manifest or domain)
    else:
        allowed = set(names)

    enabled = [name for name in names if name in allowed]
    disabled = [name for name in names if name not in allowed]
    if disabled:
        log_debug(f"{kind}: registered but disabled: {', '.join(disabled)}")

    ignored = set(ignore_unknown)
    unknown = sorted((set(manifest) | set(domain)) - set(names) - ignored)
    if unknown:
        log_warning(f"{kind}: enabled but not registered: {', '.join(unknown)}")
    return enabled
