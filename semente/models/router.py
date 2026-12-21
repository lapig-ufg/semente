"""RouterAgent: pick a model route per turn.

Wraps one backend ``Agent`` per route (built by ``build_agent``, each possibly
wrapped in a ``FallbackAgent``) and a :class:`ComplexityEvaluator`. It speaks
the ``Agent`` protocol, so the harness, channels and engines are unchanged.
Routing never fails a turn: an evaluator that raises or names an unknown route
falls back to the default route with a warning.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, is_dataclass, replace

from semente.async_utils import arun_agent
from semente.backends.base import Agent, AgentInput, AgentTurn
from semente.logging import log_info, log_warning
from semente.models.routing import ComplexityEvaluator, RoutingContext


def _metrics_dict(metrics: object) -> dict:
    """Engine metrics as a dict (bare gives a dict, agno a RunMetrics object)."""
    if metrics is None:
        return {}
    if isinstance(metrics, Mapping):
        return dict(metrics)
    to_dict = getattr(metrics, "to_dict", None)
    if callable(to_dict):
        return dict(to_dict())
    if is_dataclass(metrics):
        return asdict(metrics)
    return {"engine_metrics": str(metrics)}


class RouterAgent:
    def __init__(
        self,
        routes: Mapping[str, Agent],
        evaluator: ComplexityEvaluator,
        default: str = "primary",
    ):
        if default not in routes:
            raise ValueError(f"default route {default!r} is not among the routes {sorted(routes)}")
        self.routes = dict(routes)
        self.evaluator = evaluator
        self.default = default
        self.name = getattr(self.routes[default], "name", "agent")
        self.model = "router[" + ",".join(
            f"{n}={getattr(a, 'model', 'default')}" for n, a in self.routes.items()
        ) + "]"

    def _resolve(self, route: object) -> str:
        if isinstance(route, str) and route in self.routes:
            return route
        log_warning(
            f"router agent={self.name} evaluator={self.evaluator.name!r} returned unknown "
            f"route {route!r} (declared: {sorted(self.routes)}); using {self.default!r}"
        )
        return self.default

    def _failed(self, error: Exception) -> str:
        log_warning(
            f"router agent={self.name} evaluator={self.evaluator.name!r} failed "
            f"({type(error).__name__}: {error}); using {self.default!r}"
        )
        return self.default

    def select(self, input: AgentInput) -> str:
        try:
            return self._resolve(self.evaluator.evaluate(RoutingContext.from_input(input)))
        except Exception as error:
            return self._failed(error)

    async def aselect(self, input: AgentInput) -> str:
        try:
            return self._resolve(await self.evaluator.aevaluate(RoutingContext.from_input(input)))
        except Exception as error:
            return self._failed(error)

    def _tag(self, turn: AgentTurn, route: str) -> AgentTurn:
        label = str(getattr(self.routes[route], "model", "default"))
        log_info(
            f"router agent={self.name} route={route} model={label} "
            f"evaluator={self.evaluator.name}"
        )
        return replace(turn, metrics={**_metrics_dict(turn.metrics), "route": route, "route_model": label})

    def run(self, input: AgentInput) -> AgentTurn:
        route = self.select(input)
        return self._tag(self.routes[route].run(input), route)

    async def arun(self, input: AgentInput) -> AgentTurn:
        route = await self.aselect(input)
        return self._tag(await arun_agent(self.routes[route], input), route)
