"""Engine-neutral model provider interface.

A ``ModelProvider`` turns a :class:`ModelSpec` (``provider``/``model_id``) into
the native model object each engine needs: an agno ``Model``, a bare
``Provider`` port instance, or an ADK model. A provider implements only the
engines it supports; the others raise :class:`UnsupportedEngineError`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from semente.backends.base import ModelSpec

if TYPE_CHECKING:  # pragma: no cover
    from semente.backends.bare.providers import Provider

__all__ = [
    "ModelProvider",
    "ModelSpec",
    "UnknownProviderError",
    "UnsupportedEngineError",
]


class UnknownProviderError(ValueError):
    """A manifest/spec named a provider that is not registered."""


class UnsupportedEngineError(ValueError):
    """The provider has no implementation for the requested engine."""

    def __init__(self, provider: str, engine: str):
        super().__init__(
            f"model provider {provider!r} does not support engine {engine!r}"
        )
        self.provider = provider
        self.engine = engine


class ModelProvider:
    """Engine-neutral model provider.

    Subclass it, set ``name`` (the value used in the manifest's
    ``models.*.provider``) and implement the ``for_*`` hooks of the engines
    you support.
    """

    name: str = ""
    env_keys: tuple[str, ...] = ()  # informative (docs/CLI); checks live in the hooks

    def build(self, engine: str, spec: ModelSpec) -> Any:
        hook = {
            "agno": self.for_agno,
            "bare": self.for_bare,
            "adk": self.for_adk,
        }.get(engine)
        if hook is None:
            raise UnsupportedEngineError(self.name, engine)
        return self._checked(engine, hook(spec))

    def _checked(self, engine: str, built: Any) -> Any:
        """A hook must return a usable model; None or the wrong type fails here, not silently later."""
        if built is None:
            raise TypeError(f"model provider {self.name!r}: for_{engine} returned None; it must return a model")
        if engine in ("agno", "adk") and isinstance(built, (int, float, bytes, list, tuple, dict, set)):
            raise TypeError(f"model provider {self.name!r}: for_{engine} returned {type(built).__name__}, not a model")
        if engine == "agno" and isinstance(built, str):
            raise TypeError(f"model provider {self.name!r}: for_agno returned a string, not an agno Model")
        if engine == "adk" and isinstance(built, str) and not built.strip():
            raise TypeError(f"model provider {self.name!r}: for_adk returned an empty model name")
        if engine == "bare":
            from semente.backends.bare.providers import Provider

            if not isinstance(built, Provider):
                raise TypeError(
                    f"model provider {self.name!r}: for_bare must return a bare Provider, "
                    f"got {type(built).__name__}"
                )
        return built

    def for_agno(self, spec: ModelSpec) -> Any:
        raise UnsupportedEngineError(self.name, "agno")

    def for_bare(self, spec: ModelSpec) -> "Provider":
        raise UnsupportedEngineError(self.name, "bare")

    def for_adk(self, spec: ModelSpec) -> Any:
        raise UnsupportedEngineError(self.name, "adk")
