"""Enable/disable selection for registered channels, interfaces and gates.

Components are registered as instances (``build_app`` parameters, or
``get_harness(gates=...)``). The manifest and the app's ``DomainSpec`` only
carry names. An **empty** list means "no restriction" for that layer; when
both layers list names, a component must be enabled in both (intersection).
Names that are enabled but not registered are reported and ignored.
"""

from __future__ import annotations

from collections.abc import Iterable

from semente.logging import log_debug, log_warning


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
