# Manifest Reference

The manifest (`semente.yaml`) is the app-level configuration. Every field is
optional except `name` and `domain_module`.

```yaml
name: my-app                 # app name
language: pt-BR              # optional; loads prompts/<lang>/ if present
domain_module: domain        # import path exposing `domain_spec`
prompts_dir: domain/prompts  # optional; explicit prompts dir (overrides language)
engine: agno                 # agno (default) | adk | bare
channels: [streamlit]        # enabled channels (streamlit, whatsapp, your own)
interfaces: []               # enabled agent-facing interfaces (e.g. a2a)
gates: []                    # enabled gates registered by build_app
features:                    # booleans default to true (terms-acceptance: false)
  onboarding: true           # welcome + name/role step before the main agent; false = answer right away
  first-contact: true        # first-contact persona meeting (greet + name/role); false = no greeting/name-role
  tts: true                  # attach TTS tool to the welcoming agent
  interaction-assessment: true  # satisfaction/persona loop + DPO/SFT capture, or {enable: true, window_size: 5}
  summarization: true        # rolling conversation summary
  guardrails: true           # pluggable input guardrails (DomainSpec.guardrails)
  terms-acceptance:          # onboarding terms gate — off unless enabled
    enable: true
    file: domain/terms.md    # reference terms text (required when enabled)
    url: https://example.com/terms  # optional: link sent in the first message
property_sources: [buffer]    # optional; enabled property sources, in priority order
geo_files:                   # optional; geo files registered as global feature sources
  plots: data/plots.geojson  # path relative to this file
feature_types:               # optional; custom feature (ROI) interfaces, see Features
  farm:
    attributes: { owner_name: { type: str, required: true } }
models:                      # optional override of env-var model config
  primary: { provider: google, id: gemini-3.5-flash-lite }
  fallback: { provider: ollama, id: gemma4:31b-cloud }
```

## Fields

| Field | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | — | App name; formatted into the onboarding prompts and shown in `semente status`. |
| `language` | `str` | `en` | Selects `prompts/<language>/` when it exists. |
| `domain_module` | `str` | `domain` | Import path of the module exposing `domain_spec`. |
| `prompts_dir` | `str` | — | Explicit prompts directory (relative to cwd). Overrides `language`. |
| `engine` | `str` | `agno` | Agent engine: `agno`, `adk`, or `bare`. See [Engines](engines.md). |
| `channels` | `list` | `[streamlit]` | Enabled channels. `streamlit` is the launcher UI; `whatsapp` and custom names are mounted by `build_app` when registered there. |
| `interfaces` | `list` | `[]` | Enabled agent-facing interfaces (`a2a`, custom names). |
| `gates` | `list` | `[]` | Enabled gates registered by `build_app(gates=[...])`. |
| `features` | `dict` | all `true` (except `terms-acceptance`) | Feature toggles (see below). |
| `models` | `dict` | — | Overrides the `.env` model config. |
| `property_sources` | `list` (or one `str`) | `[buffer]` when omitted or empty | Keys of the enabled [property sources](property-sources.md), in priority order. A single string is one key; anything other than a string or list of strings raises `ValueError`. `SEMENTE_PROPERTY_SOURCES` takes precedence (ignored if it holds only separators). |
| `geo_files` | `dict` (name → path) | `{}` | Geo files registered as global [feature sources](features.md#_3-geo-files-as-a-global-source); paths are relative to the manifest; a missing or corrupted file stops startup. Needs the `geo` extra. |
| `feature_types` | `dict` (name → definition) | `{}` | Custom [feature](features.md) interfaces (`description`, typed `attributes`). Validated at load (`ValueError` with the path). When present, the harness adds the feature CRUD tools and describes the types to the agent. |

## Component enable/disable

`channels`, `interfaces` and `gates` only **enable or disable** components
registered in code:

```python
app = build_app(
    "semente.yaml",
    channels=[MyChannel()],
    interfaces=[A2A()],
    gates=[MyGate()],
)
```

- A component passed to `build_app` but not listed here is registered but
  inert (logged, not mounted/run).
- If a listed name is a built-in (`whatsapp`, `a2a`) and no instance was
  passed, it is imported automatically from the built-in registry. Custom
  components still need an instance in code. There are no built-in gates yet.
- `DomainSpec.channels`, `DomainSpec.interfaces` and `DomainSpec.gates` can
  narrow the set further. When both the manifest and the domain list names,
  a component must be enabled in **both**.
- An empty list means "no restriction" from that layer.

The always-on base HTTP API (`/v1`) is mounted by `build_app` regardless of
these lists; see [Base API](api.md).

## Engine resolution

The manifest `engine` field is the first resolver. When absent, Semente falls
back to the `SEMENTE_ENGINE` environment variable, then the `agno` default:

```bash
export SEMENTE_ENGINE=adk    # applies when the manifest has no engine field
```

## Feature toggles

| Toggle | When off |
|---|---|
| `onboarding` | The whole onboarding gate (terms + name/role) is skipped: every turn goes straight to the main agent, even for a brand-new anonymous user. Meant for single-purpose bots such as [Groot](/showcase/groot). On by default. |
| `first-contact` | The greeting and the persona meeting are both skipped: no first-contact turn and name/role are never asked. Terms acceptance, when enabled, still runs its terms stage (whose prompt greets the user). When this and `terms-acceptance` are both off, the welcoming agent is never called. On by default. |
| `tts` | The welcoming agent is built without the TTS tool. |
| `interaction-assessment` | The whole loop — satisfaction agent, DPO/SFT persistence and capture, persona updates, and remediation — is omitted from the run. Boolean or `{enable, window_size}` — see [Feedback & Fine-Tuning](feedback.md). |
| `summarization` | The rolling conversation summary stage is omitted. |
| `guardrails` | The app's guardrail chain (`DomainSpec.guardrails`) is skipped everywhere — see [Guardrails](guardrails.md). |
| `terms-acceptance` | The terms stage is skipped: new users go straight to the persona stage (and the DB gate never asks for an acceptance row). Off by default. |

Absent keys default to enabled, **except `terms-acceptance`, which is off
unless enabled** — a domain-neutral framework cannot assume the app has terms
to accept. Turn the whole subsystem off with
`interaction-assessment: false` (it also saves an LLM call per turn).

### Terms acceptance

When enabled, the welcoming agent's first message asks the user to accept the
Terms of Use, and `accept_terms_and_conditions` records the acceptance in the
`user_terms_acceptance` table. `file` is the reference text the agent may quote
if the user asks questions (the full text is never pasted unprompted); `url` is
optional and, when set, is sent verbatim in that first message. A missing or
unreadable `file` fails at startup — consent is never recorded without terms
the user could have read. Paths are resolved relative to `semente.yaml`.

The first `semente feature terms-acceptance --enable` (or
`feature add terms-acceptance`) scaffolds `domain/terms_example.md` and
configures `file` for you; replace that example with your real terms. Existing
files and an already-configured `file` are never overwritten.

### First contact

`first-contact` controls the first-contact stage that normally follows the
terms: the welcoming agent greets the user and asks for their name and role
once. With it off, there is no first-contact turn and name/role are never
requested; the main agent handles the conversation. Terms acceptance, when
enabled, still runs its terms stage and remains a hard gate (that stage greets
the user while asking for consent). If both `first-contact` and
`terms-acceptance` are off, there is nothing to onboard and the welcoming agent
is never called. The persona management loop (`interaction-assessment`) is
unaffected — it keeps refining preferences and regionality; only the
declaration of name/role is skipped.

## Model resolution

Models are configured primarily through environment variables:

| Env var | Description |
|---|---|
| `PRIMARY_MODEL_PROVIDER` | `google` or `ollama` |
| `PRIMARY_MODEL_ID` | e.g. `gemini-3.5-flash-lite` |
| `FALLBACK_MODEL_PROVIDER` / `FALLBACK_MODEL_ID` | Optional fallback model |
| `GOOGLE_API_KEY` | Required for the `google` provider |
| `OLLAMA_API_KEY` / `OLLAMA_HOST` | For the `ollama` provider |

The manifest `models` block overrides these per-app:

```yaml
models:
  primary: { provider: google, id: gemini-3.5-flash-lite }
  fallback: { provider: ollama, id: gemma4:31b-cloud }
```

Optional keys per model entry and under `models`:

| Key | Meaning |
|---|---|
| `models.<primary\|fallback>.thinking` | `off`, `minimal`, `low`, `medium`, `high` or an int token budget |
| `models.routes.<name>` | Extra named model (`provider`, `id`, optional `thinking`); turns routing on |
| `models.router.evaluator` / `.options` | Which registered evaluator picks the route, and its options |

```yaml
models:
  primary: { provider: google, id: gemini-3.5-flash-lite }
  routes:
    heavy: { provider: google, id: gemini-3.5-pro, thinking: high }
  router: { evaluator: heuristic, options: { min_chars: 500 } }
```

See [Models](/guide/models#routing-light-and-heavy-models) for the semantics.
Invalid values fail when the manifest loads.

`provider` accepts any registered name, not only `google` and `ollama`; see
[Models](/guide/models#providers) to write and register your own.

## A2A agent card

Optional `a2a` block that customizes the Agent Card served by the
[A2A interface](/guide/interfaces#built-in-a2a). Without it, the card uses the
manifest name and a default `chat` skill.

```yaml
a2a:
  description: Answers questions about the Semente framework.
  version: 1.0.0
  skills:
    - id: semente-docs-qa
      name: Semente docs Q&A
      description: Explains Semente concepts and cites the docs.
      tags: [docs, semente]
      examples: [What is the Harness?]
```

## WhatsApp location pin

Optional `whatsapp` block. `location_pin` picks the `FeatureSource` and feature type that a
location pin received on WhatsApp registers; both are validated at startup. The `Whatsapp(...)`
constructor parameters override it. See [Channels](/guide/channels#location-pins).

```yaml
whatsapp:
  location_pin:
    source: plots        # a registered FeatureSource key
    feature_type: farm   # optional when exactly one feature type is declared
```

## Environment variables

Semente reads configuration from a `.env` file in the working directory
(loaded via `python-dotenv`).

| Variable | Purpose |
|---|---|
| `APP_ENV` | `development` (default), `stagging`, or `production` |
| `DATABASE_TYPE` | `sqlite` (dev) or `postgres` (prod) |
| `SEMENTE_MANIFEST` | Path to the manifest (default `semente.yaml`) |
| `SEMENTE_ENGINE` | Engine when the manifest has no `engine` field (`agno`, `adk`, `bare`) |
| `SEMENTE_DEMO` | Set by `semente launch streamlit --demo`; boots the built-in demo domain |
| `SEMENTE_PROPERTY_SOURCES` | Comma-separated property source keys; overrides the manifest `property_sources` |
| `SEMENTE_PROMPTS_DIR` | Prompts directory (overridden by manifest `prompts_dir`) |
| `TTS_MODEL` | TTS model id (default `gemini-3.1-flash-tts-preview`) |
| `POSTGRES_*` | PostgreSQL connection (prod) |
| `PGVECTOR_*` | PgVector connection (knowledge base) |
| `WHATSAPP_*` | WhatsApp Business API credentials |
| `VALKEY_*` | Valkey/Redis (WhatsApp debouncing, prod) |
| `A2A_API_KEY` | Optional key protecting `POST /a2a` |
| `A2A_PUBLIC_URL` | Public base URL advertised in the Agent Card |
| `GEE_*` | Earth Engine service account (geospatial domains) |
| `S3_*` | S3-compatible storage (media, prod) |

See `.env.example` in the repository for the full list.
