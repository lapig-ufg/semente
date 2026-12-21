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

This also applies to `models.fallback`, and to a fallback set only through the environment
(`FALLBACK_MODEL_PROVIDER=ollama`): on `bare` or `adk` it used to build a fallback that silently called Gemini,
and it now fails at startup (the message says the value came from the env). **Change note:** an existing bare/ADK
app with `FALLBACK_MODEL_PROVIDER=ollama` must remove it or move to a provider that supports the engine.

Without any `models` block and without a non-Google fallback in the environment, behavior is unchanged: the
model comes from the `PRIMARY_MODEL_*` env vars on agno, and from the engine default on bare and ADK.

### Writing a custom provider

Subclass `ModelProvider`, set `name`, and implement the hook of each engine you
want. This example is a provider for the `bare` engine (it needs no vendor
library and runs offline). Save it as `domain/upper.py` in your app:

```python
# domain/upper.py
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
from semente.domain import DomainSpec
from semente.models import register_provider

from .upper import UpperProvider

register_provider(UpperProvider)
domain_spec = DomainSpec(name="shout")
```

The app needs this `domain/__init__.py` (the manifest's `domain_module`, default `domain`) exposing a
`domain_spec`, even when it declares nothing else.

The registry is **global to the process**: `build_app(providers=[...])` and `register_provider(...)` write
to it, so a provider with the same `name` replaces the previous one (this is also how you replace a
built-in), and it stays registered for every app built afterwards in the same process (tests should call
`unregister_provider`).

Registering a provider with the name of a built-in (`google`, `ollama`)
replaces it. An unknown name fails at startup:

```text
ValueError: models.primary: unknown model provider 'upper' (available: google, ollama); register it with build_app(providers=[...]) or semente.models.register_provider(...)
```

`semente provider primary <name>` accepts custom names too (with a warning,
because it can only write the manifest). `semente provider key` only works for
the built-ins, since their key names are known.

## Routing: light and heavy models

By default one model answers every turn. With routing, an **evaluator** looks at
each turn and picks a model: a light, fast, cheap one for simple messages, and
a bigger one (with thinking) for complex requests. This saves tokens without
hurting the hard cases.

```yaml
models:
  primary: { provider: google, id: gemini-3.5-flash-lite }      # the light/default route
  fallback: { provider: ollama, id: gemma4:31b-cloud }          # optional, unchanged
  routes:                                                       # routing is ON when non-empty
    heavy: { provider: google, id: gemini-3.5-pro, thinking: high }
  router:                                                       # optional
    evaluator: heuristic        # a registered evaluator name (default: heuristic)
    options: { min_chars: 500 } # keyword arguments for the evaluator
```

- `primary` is the **default route**. `routes.<name>` adds named models; the
  conventional heavy route is `heavy`. Names are lowercase (`[a-z][a-z0-9_]*`)
  and cannot be `primary` or `fallback`. Each route needs `provider` and `id`.
- The evaluator returns a route **name**, so you can have more than two models.
- Without `models.routes`, nothing changes: no router is built.
- **Fallback composes per route**: when `models.fallback` exists, every route is
  wrapped in it, so a failing heavy model retries on the fallback.
- **Scope**: only the main agent is routed. The welcoming agent and the
  sub-agents (summary, persona, feedback, media) keep their own models.
- If the evaluator raises or returns a route that is not declared, the turn goes
  to `primary` and a warning is logged. A routing problem never fails a turn.
- The chosen route is added to the turn metrics (`turn.metrics["route"]` and
  `turn.metrics["route_model"]`) and logged at INFO, so you can tune it.
- Misconfiguration fails at startup: an evaluator that needs a route you did not
  declare, an unknown evaluator name, or invalid `router.options`.

A complete offline example (custom provider plus custom evaluator, runnable with
no network) is in `examples/model-routing`:

```bash
cd examples/model-routing && python demo.py
```

`demo.py` needs no API key. Serving the example with `main.py` (`build_app`) also builds the welcoming
agent and the sub-agents, which use the default Gemini model, so it needs a `GOOGLE_API_KEY` to start; any
placeholder value works for building, and only a turn that reaches those agents would call Gemini.

### The default evaluator

`heuristic` is deterministic, offline and free: no LLM call, no latency. A turn
goes to `heavy` when any of these is true, otherwise to `primary`:

- the text has at least `min_chars` characters (default `500`);
- the text contains a heavy keyword (English and Portuguese: "analyze",
  "compare", "step by step", "calcule", "passo a passo", ...). Matching ignores
  case and accents and is a substring test;
- the turn has files attached (`heavy_on_files`, default on);
- the turn carries a geo payload (`heavy_on_geo`, default on).

| Option | Default | Meaning |
|---|---|---|
| `route` | `heavy` | Route name returned for complex turns |
| `min_chars` | `500` | Length threshold (int > 0) |
| `keywords` | built-in list | Replaces the keyword list (`[]` disables the rule) |
| `extra_keywords` | `[]` | Adds to the keyword list |
| `heavy_on_files` | `true` | Files escalate |
| `heavy_on_geo` | `true` | Geo input escalates |

The `fixed` evaluator always returns one route (`options: { route: heavy }`);
use it to test the heavy model or run an A/B.

### Custom evaluator

Subclass `ComplexityEvaluator`, return a route name, and register it with
`@complexity_evaluator` in your domain package (it is imported before agents are
built):

```python
from semente.models import ComplexityEvaluator, RoutingContext, complexity_evaluator


@complexity_evaluator("by_user")
class ByUser(ComplexityEvaluator):
    routes = ("heavy",)  # routes it may return besides "primary"; checked at startup

    def __init__(self, vip_users=()):
        if isinstance(vip_users, str) or not all(isinstance(u, str) for u in vip_users):
            raise ValueError("vip_users must be a list of strings")  # a bare string would become a set of letters
        self.vip_users = set(vip_users)

    def evaluate(self, ctx: RoutingContext) -> str:
        return "heavy" if ctx.user_id in self.vip_users else "primary"
```

```yaml
models:
  routes:
    heavy: { provider: google, id: gemini-3.5-pro }
  router:
    evaluator: by_user
    options: { vip_users: [ana, bruno] }
```

The harness calls `evaluate` on the sync path (`run`) and `aevaluate` on the async path (`arun`), which is what
channels use. An evaluator that overrides only one of them would route the two paths differently. Implement
`evaluate` and let `aevaluate` inherit it, or implement both with the same rule (the LLM-based example below does).

Validate your options in `__init__`: they come straight from the YAML, so `vip_users: ana` (a string, not a
list) would otherwise silently become a set of letters. A `ValueError` raised there is reported with the
`models.router.options` prefix.

`RoutingContext` is read-only: `text`, `images`, `audio`, `files` (counts),
`has_geo`, `session_state`, `user_id`, and `input` (the full `AgentInput`).
Override `aevaluate` for async work; the default calls `evaluate`.

### LLM-based evaluator (extension)

An LLM can judge complexity better than rules, at the price of an extra call on
every turn (cost and latency, which partly defeats the point). Semente does not
ship one; this is a starting point. A judge can fail in two ways: the call raises, or it returns
something that is not a route (for example an error payload as the reply text). The example treats both the same
way and falls back to the heuristic whenever the reply is not exactly `heavy` or `primary`:

```python
from semente.async_utils import arun_agent
from semente.backends.base import AgentInput, AgentSpec, ModelSpec
from semente.backends.registry import get_backend
from semente.models import ComplexityEvaluator, HeuristicEvaluator, complexity_evaluator

JUDGE = "Reply with exactly one word: heavy if the request needs deep reasoning, else primary."


@complexity_evaluator("llm")
class LlmEvaluator(ComplexityEvaluator):
    routes = ("heavy",)

    def __init__(self, provider="google", id="gemini-3.5-flash-lite"):
        spec = AgentSpec(name="router", instructions=lambda ctx: JUDGE,
                         model=ModelSpec(provider, id))
        self._judge = get_backend().build_agent(spec)
        self._heuristic = HeuristicEvaluator()

    @staticmethod
    def _parse(text: str) -> str | None:
        """The judge's route, or None when the answer is anything but exactly one of the two words
        (an error payload, an empty reply, free text)."""
        answer = (text or "").strip().lower().strip(".")
        return answer if answer in ("heavy", "primary") else None

    def evaluate(self, ctx):
        try:
            route = self._parse(self._judge.run(AgentInput(text=ctx.text)).content)
        except Exception:
            route = None
        return route or self._heuristic.evaluate(ctx)

    async def aevaluate(self, ctx):
        try:
            route = self._parse((await arun_agent(self._judge, AgentInput(text=ctx.text))).content)
        except Exception:
            route = None
        return route or self._heuristic.evaluate(ctx)
```

## Thinking

`thinking` is set per model (`primary`, `fallback` or any route). Omitted, the
model is left untouched, which is today's behavior.

| Value | Meaning |
|---|---|
| `off` | Disable thinking (Gemini: budget 0; Ollama: `think=false`) |
| `minimal`, `low`, `medium`, `high` | Thinking level (Gemini 3.x: `thinking_level`; Ollama: `think=true`) |
| an integer `>= 0` | Token budget (Gemini 2.5: `thinking_budget`; Ollama: `0` is off, else on) |

`true`/`false` and negative numbers are rejected when the manifest loads.

| Engine | Provider | Applied as |
|---|---|---|
| agno | `google` | `thinking_level` or `thinking_budget` on the Gemini model |
| agno | `ollama` | `request_params={"think": ...}` |
| bare | `google` | `ThinkingConfig` on every request (sync and async) |
| adk | any | **Not applied**; a warning is logged at startup |

`thinking` is applied only by the built-in `google` provider (agno and bare) and `ollama` (agno); ADK ignores
it. A custom provider receives it as `spec.thinking` and decides what to do with it.

Matching the value to the model generation is your responsibility: Gemini 2.5
takes a budget, Gemini 3.x takes a level. If the API rejects it, the error goes
through the fallback when one is configured.
