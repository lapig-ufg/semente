"""Process-level model provider registry.

Mirrors ``backends.registry.set_engine`` and
``property_sources.register_source``: apps register custom providers (in
``domain/__init__.py`` or via ``build_app(providers=[...])``); the built-ins
``google`` and ``ollama`` resolve lazily by name. A registered provider with
the same name overrides the built-in.
"""

from __future__ import annotations

import importlib
from typing import Iterable

from semente.logging import log_debug
from semente.models.base import ModelProvider, UnknownProviderError

_BUILTIN: dict[str, str] = {
    "google": "semente.models.builtin:GoogleProvider",
    "ollama": "semente.models.builtin:OllamaProvider",
}

_registered: dict[str, ModelProvider] = {}
_builtin_cache: dict[str, ModelProvider] = {}


def register_provider(provider: ModelProvider | type[ModelProvider]) -> ModelProvider:
    """Register an instance (or a class, instantiated with no args)."""
    if isinstance(provider, type):
        if not issubclass(provider, ModelProvider):
            raise TypeError(f"{provider!r} is not a ModelProvider subclass")
        provider = provider()
    if not isinstance(provider, ModelProvider):
        raise TypeError(f"{provider!r} is not a ModelProvider")
    name = getattr(provider, "name", "")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(
            f"{type(provider).__name__} must set a non-empty string `name`"
        )
    if name in _registered:
        log_debug(f"model provider {name!r} replaced")
    _registered[name] = provider
    log_debug(f"model provider registered: {name}")
    return provider


def register_providers(
    items: Iterable[ModelProvider | type[ModelProvider]] | None,
) -> list[ModelProvider]:
    return [register_provider(item) for item in (items or [])]


def unregister_provider(name: str) -> None:
    """Remove a registered provider (built-ins cannot be removed)."""
    del _registered[name]


def _builtin(name: str) -> ModelProvider | None:
    target = _BUILTIN.get(name)
    if target is None:
        return None
    if name not in _builtin_cache:
        module, _, attr = target.partition(":")
        _builtin_cache[name] = getattr(importlib.import_module(module), attr)()
    return _builtin_cache[name]


def available_providers() -> list[str]:
    return sorted(set(_registered) | set(_BUILTIN))


def get_provider(name: str) -> ModelProvider:
    if name in _registered:
        return _registered[name]
    builtin = _builtin(name)
    if builtin is not None:
        return builtin
    raise UnknownProviderError(
        f"unknown model provider {name!r} (available: "
        f"{', '.join(available_providers())}); register it with "
        "build_app(providers=[...]) or semente.models.register_provider(...)"
    )


def _reset_for_tests() -> None:
    _registered.clear()
    _builtin_cache.clear()
