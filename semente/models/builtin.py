"""Built-in providers (``google``, ``ollama``).

Engine hooks import lazily from ``semente/backends/<engine>/`` so engine
libraries are only imported by the engine that needs them.
"""

from __future__ import annotations

from typing import Any

from semente.models.base import ModelProvider, ModelSpec


class GoogleProvider(ModelProvider):
    name = "google"
    env_keys = ("GOOGLE_API_KEY",)

    def for_agno(self, spec: ModelSpec) -> Any:
        from semente.backends.agno.models import gemini_model

        return gemini_model(spec.model_id, getattr(spec, "thinking", None))

    def for_bare(self, spec: ModelSpec) -> Any:
        from semente.backends.bare.providers import GeminiProvider

        return GeminiProvider(
            model_id=spec.model_id, thinking=getattr(spec, "thinking", None)
        )

    def for_adk(self, spec: ModelSpec) -> Any:
        return spec.model_id


class OllamaProvider(ModelProvider):
    name = "ollama"
    env_keys = ("OLLAMA_HOST", "OLLAMA_API_KEY")

    def for_agno(self, spec: ModelSpec) -> Any:
        from semente.backends.agno.models import ollama_model

        return ollama_model(spec.model_id, getattr(spec, "thinking", None))
