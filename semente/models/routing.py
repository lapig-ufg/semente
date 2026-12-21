"""Complexity evaluators: decide which model route answers a turn.

An evaluator receives a read-only :class:`RoutingContext` and returns a route
name: ``"primary"`` (the light/default model) or one of the names declared
under ``models.routes``. The default :class:`HeuristicEvaluator` is
deterministic and offline, so routing costs no tokens and no latency. Write
your own by subclassing :class:`ComplexityEvaluator` and registering it with
``@complexity_evaluator("name")``; select it with ``models.router.evaluator``.
"""

from __future__ import annotations

import re
import types
import unicodedata
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

from semente.backends.base import AgentInput
from semente.logging import log_debug

_ROUTE_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


@dataclass(frozen=True)
class RoutingContext:
    """What an evaluator may look at for one turn."""

    text: str  # raw user text (run_input.input when it is a str, else input.text)
    images: int
    audio: int
    files: int
    has_geo: bool  # the turn carries a GeoInput
    session_state: Mapping[str, Any]  # read-only view
    user_id: str | None
    input: AgentInput  # escape hatch for advanced evaluators

    @classmethod
    def from_input(cls, input: AgentInput) -> "RoutingContext":
        run_input = input.run_input
        raw = getattr(run_input, "input", None)
        text = raw if isinstance(raw, str) else (input.text or "")
        return cls(
            text=text,
            images=len(input.images or []),
            audio=len(input.audio or []),
            files=len(input.files or []),
            has_geo=getattr(run_input, "geo", None) is not None,
            session_state=types.MappingProxyType(input.session_state or {}),
            user_id=input.user_id,
            input=input,
        )


class ComplexityEvaluator(ABC):
    """Chooses the route for a turn. Subclass and implement :meth:`evaluate`."""

    name: str = ""
    # Routes this evaluator may return besides "primary"; checked at build time.
    routes: tuple[str, ...] = ()

    @abstractmethod
    def evaluate(self, ctx: RoutingContext) -> str:
        """Return a route name."""

    async def aevaluate(self, ctx: RoutingContext) -> str:
        """Async variant; cheap evaluators keep the sync one, LLM-based ones override this."""
        return self.evaluate(ctx)


DEFAULT_HEAVY_KEYWORDS: tuple[str, ...] = (
    # English
    "analyze", "analyse", "compare", "step by step", "calculate", "estimate",
    "pros and cons", "trade-off", "strategy", "evaluate", "explain why",
    # Portuguese (accent-free: the text is normalized before matching)
    "analise", "analisar", "comparar", "passo a passo", "calcule", "calcular",
    "estime", "estrategia", "vantagens e desvantagens", "avalie",
    "explique por que", "planejamento", "planeje",
)


def _normalize(text: str) -> str:
    """NFKD, strip combining marks, lowercase."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def _check_route(route: Any) -> str:
    if not isinstance(route, str) or not _ROUTE_NAME.match(route) or route == "primary":
        raise ValueError(f"route must be a lowercase name other than 'primary', got {route!r}")
    return route


def _check_words(name: str, words: Any) -> Sequence[str]:
    """A list of strings; a bare string would be iterated per character."""
    if isinstance(words, str) or not isinstance(words, (list, tuple)) or not all(isinstance(w, str) for w in words):
        raise ValueError(f"{name} must be a list of strings, got {words!r}")
    return words


class HeuristicEvaluator(ComplexityEvaluator):
    """Deterministic rules: long text, a heavy keyword, files or a geo payload.

    Matching is a normalized substring test (accent-free, lowercase), so the
    keyword ``"analise"`` matches ``"Análise"``. Anything else goes to
    ``"primary"``.
    """

    name = "heuristic"

    def __init__(
        self,
        route: str = "heavy",
        min_chars: int = 500,
        keywords: Sequence[str] | None = None,
        extra_keywords: Sequence[str] = (),
        heavy_on_files: bool = True,
        heavy_on_geo: bool = True,
    ):
        self.route = _check_route(route)
        if isinstance(min_chars, bool) or not isinstance(min_chars, int) or min_chars <= 0:
            raise ValueError(f"min_chars must be an int > 0, got {min_chars!r}")
        self.min_chars = min_chars
        base = DEFAULT_HEAVY_KEYWORDS if keywords is None else _check_words("keywords", keywords)
        _check_words("extra_keywords", extra_keywords)
        for flag, value in (("heavy_on_files", heavy_on_files), ("heavy_on_geo", heavy_on_geo)):
            if not isinstance(value, bool):
                raise ValueError(f"{flag} must be true or false, got {value!r}")
        self.keywords = tuple(k for k in (_normalize(k).strip() for k in (*base, *extra_keywords)) if k)
        self.heavy_on_files = heavy_on_files
        self.heavy_on_geo = heavy_on_geo
        self.routes = (self.route,)

    def evaluate(self, ctx: RoutingContext) -> str:
        text = ctx.text or ""
        if len(text) >= self.min_chars:
            return self._heavy(f"length {len(text)} >= {self.min_chars}")
        normalized = _normalize(text)
        for keyword in self.keywords:
            if keyword in normalized:
                return self._heavy(f"keyword {keyword!r}")
        if self.heavy_on_files and ctx.files:
            return self._heavy(f"{ctx.files} file(s)")
        if self.heavy_on_geo and ctx.has_geo:
            return self._heavy("geo input")
        log_debug("router heuristic: no rule fired -> primary")
        return "primary"

    def _heavy(self, rule: str) -> str:
        log_debug(f"router heuristic: {rule} -> {self.route}")
        return self.route


class FixedEvaluator(ComplexityEvaluator):
    """Always the same route; for tests, A/B runs or forcing the heavy model."""

    name = "fixed"

    def __init__(self, route: str = "primary"):
        self.route = route
        self.routes = (route,) if route != "primary" else ()

    def evaluate(self, ctx: RoutingContext) -> str:
        return self.route


E = TypeVar("E", bound=ComplexityEvaluator)

_evaluators: dict[str, Callable[..., ComplexityEvaluator]] = {}


def register_evaluator(name: str, factory: Callable[..., ComplexityEvaluator]) -> None:
    """Register a factory (usually the class) under ``name``; replaces the same name."""
    if not isinstance(name, str) or not name:
        raise ValueError("evaluator name must be a non-empty string")
    _evaluators[name] = factory
    log_debug(f"complexity evaluator registered: {name}")


def complexity_evaluator(name: str) -> Callable[[type[E]], type[E]]:
    """Class decorator: ``@complexity_evaluator("mine")`` registers the class."""

    if not isinstance(name, str):
        raise TypeError("use @complexity_evaluator('name'), with the name in parentheses")

    def decorator(cls: type[E]) -> type[E]:
        if "name" not in cls.__dict__ or not cls.__dict__["name"]:
            cls.name = name  # logs and warnings show evaluator='<key>'
        register_evaluator(name, cls)
        return cls

    return decorator


def available_evaluators() -> list[str]:
    return sorted(_evaluators)


def get_evaluator(name: str, **options: Any) -> ComplexityEvaluator:
    """Build the evaluator registered as ``name`` with ``options``."""
    factory = _evaluators.get(name)
    if factory is None:
        raise ValueError(
            f"unknown complexity evaluator {name!r} (available: "
            f"{', '.join(available_evaluators())}); register it with "
            "@complexity_evaluator(...) in your domain"
        )
    try:
        evaluator = factory(**options)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"models.router.options invalid for evaluator {name!r}: {exc}") from exc
    if not isinstance(evaluator, ComplexityEvaluator):
        raise TypeError(
            f"evaluator {name!r} must produce a ComplexityEvaluator, got {type(evaluator).__name__}"
        )
    return evaluator


register_evaluator("heuristic", HeuristicEvaluator)
register_evaluator("fixed", FixedEvaluator)
