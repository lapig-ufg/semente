"""model-routing domain: an offline demo of model providers and light/heavy routing.

Two extension points of ``semente.models`` are shown, both engine-free:

* ``EchoProvider`` is a custom ``ModelProvider`` (no network, no API key). It
  answers ``"[<model id>] <your message>"``, so the reply tells you which
  route handled the turn.
* ``keyword_or_long`` is a custom ``ComplexityEvaluator`` (a registered
  ``HeuristicEvaluator`` with extra domain keywords) selected in
  ``semente.yaml`` under ``models.router``.
"""

from semente.backends.bare.providers import GenerateResult, Provider
from semente.domain import DomainSpec
from semente.models import (
    HeuristicEvaluator,
    ModelProvider,
    complexity_evaluator,
    register_provider,
)


class _EchoBareProvider(Provider):
    """A bare-engine Provider that echoes the user's message."""

    name = "echo"

    def __init__(self, model_id: str):
        self.default_model = model_id

    def generate(self, system, message=None, model_id=None, tools=None, history=None, media=None):
        user = history[-1]["content"] if history else (message or "")
        return GenerateResult(text=f"[{model_id or self.default_model}] {user}")


class EchoProvider(ModelProvider):
    name = "echo"

    def for_bare(self, spec):
        return _EchoBareProvider(spec.model_id)


register_provider(EchoProvider)


@complexity_evaluator("keyword_or_long")
class KeywordOrLong(HeuristicEvaluator):
    """Heavy on long text, the default keywords, or these domain keywords."""

    name = "keyword_or_long"

    def __init__(self, min_chars: int = 200):
        super().__init__(min_chars=min_chars, extra_keywords=["zoneamento", "rotacao de pastagem"])


domain_spec = DomainSpec(name="Model routing demo")
