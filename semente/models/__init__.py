"""Model providers: an engine-neutral interface plus a registry."""

from semente.models.base import (
    ModelProvider,
    ModelSpec,
    UnknownProviderError,
    UnsupportedEngineError,
)
from semente.models.builtin import GoogleProvider, OllamaProvider
from semente.models.router import RouterAgent
from semente.models.routing import (
    ComplexityEvaluator,
    FixedEvaluator,
    HeuristicEvaluator,
    RoutingContext,
    available_evaluators,
    complexity_evaluator,
    get_evaluator,
    register_evaluator,
)
from semente.models.registry import (
    available_providers,
    get_provider,
    register_provider,
    register_providers,
    unregister_provider,
)

__all__ = [
    "ModelProvider",
    "ModelSpec",
    "UnknownProviderError",
    "UnsupportedEngineError",
    "GoogleProvider",
    "OllamaProvider",
    "register_provider",
    "register_providers",
    "unregister_provider",
    "get_provider",
    "available_providers",
    "RouterAgent",
    "ComplexityEvaluator",
    "HeuristicEvaluator",
    "FixedEvaluator",
    "RoutingContext",
    "register_evaluator",
    "complexity_evaluator",
    "get_evaluator",
    "available_evaluators",
]
