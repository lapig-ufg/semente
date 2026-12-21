# Models

Which model answers a turn is configured in the manifest `models` block (see
[Manifest](/guide/manifest#model-resolution)). This page covers how Semente turns
a `provider` name into a model object, and how to plug in your own.

## Providers

A **provider** is the object that knows how to build a model for each engine.
Every `models.*.provider` value in `semente.yaml` names a registered provider.
There is no `if/else` on provider names in the build code: the engines ask the
registry.

```python
from semente.models import ModelProvider

class ModelProvider:
    name: str = ""                    # the value used in the manifest
    env_keys: tuple[str, ...] = ()    # informative: env vars the provider reads

    def for_agno(self, spec): ...     # return an agno Model
    def for_bare(self, spec): ...     # return a bare Provider (the port)
    def for_adk(self, spec): ...      # return an ADK model (a string or BaseLlm)
```

`spec` is a `ModelSpec` with `provider` and `model_id`. A provider implements
**only the engines it supports**; the others raise
`UnsupportedEngineError("model provider 'x' does not support engine 'bare'")`.

### Built-in providers

| Provider | agno | bare | adk |
|---|---|---|---|
| `google` | yes | yes | yes |
| `ollama` | yes | no | no |

`ollama` on `bare` or `adk` used to fall back to Gemini (bare) or ignore the
provider (ADK). It now fails at startup with a message that names the manifest
key, for example `models.primary: model provider 'ollama' does not support engine 'bare'`.

Without any `models` block, behavior is unchanged: the model comes from the
`PRIMARY_MODEL_*` env vars on agno, and from the engine default on bare and ADK.

### Writing a custom provider

Subclass `ModelProvider`, set `name`, and implement the hook of each engine you
want. This example is a provider for the `bare` engine (it needs no vendor
library and runs offline):

```python
from semente.backends.bare.providers import GenerateResult, Provider
from semente.models import ModelProvider


class _UpperProvider(Provider):
    """A bare-engine Provider: one typed round-trip, text in, text out."""

    name = "upper"

    def __init__(self, model_id: str):
        self.default_model = model_id

    def generate(self, system, message=None, model_id=None, tools=None,
                 history=None, media=None):
        user = history[-1]["content"] if history else (message or "")
        return GenerateResult(text=f"[{model_id or self.default_model}] {user.upper()}")


class UpperProvider(ModelProvider):
    name = "upper"

    def for_bare(self, spec):
        return _UpperProvider(spec.model_id)
```

Then use it in the manifest:

```yaml
engine: bare
models:
  primary: { provider: upper, id: shout-1 }
```

### Registering providers

Pass a list when you build the app. Instances and classes are both accepted (a
class is instantiated with no arguments):

```python
from semente.build import build_app

app = build_app("semente.yaml", providers=[UpperProvider()])
```

Apps started by `semente launch streamlit` call `get_harness()` with no
arguments, so register from the domain package instead; it is imported before
agents are built:

```python
# domain/__init__.py
from semente.models import register_provider

register_provider(UpperProvider)
```

Registering a provider with the name of a built-in (`google`, `ollama`)
replaces it. An unknown name fails at startup:

```text
ValueError: models.primary: unknown model provider 'upper' (available: google, ollama); register it with build_app(providers=[...]) or semente.models.register_provider(...)
```

`semente provider primary <name>` accepts custom names too (with a warning,
because it can only write the manifest). `semente provider key` only works for
the built-ins, since their key names are known.
