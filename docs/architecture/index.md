# Architecture

Semente is a **domain-neutral harness**: a multi-agent chat pipeline the
framework assembles for you, plus three seams where your app plugs in — the
**domain** (`DomainSpec`), the **manifest** (`semente.yaml`), and the **engine
port** (swappable LLM backends).

```
your app                          Semente (the framework)
─────────                         ────────────────────────
domain/__init__.py  ──┐
semente.yaml        ──┼──►  Harness (turn pipeline) ──► engine backend
optional channels   ──┘        │                          (agno | adk | bare)
override prompts    ──        sub-agents, tools, DB, TTS, geo
```

## The turn pipeline (the Harness)

`Harness.arun(...)` is the canonical pipeline and `Harness.run(...)` is its
synchronous facade (used by Streamlit). Async channels and the base API await
`arun`; blocking boundaries (SQLAlchemy, geo conversion, TTS, sync-only tools)
are offloaded internally with `asyncio.to_thread`.

`Harness` (`semente/core/harness.py`) owns one user turn end-to-end. Every
channel (Streamlit, WhatsApp) calls the same `get_harness().run(...)` /
`await get_harness().arun(...)` pipeline.

```
                      ┌─────────────────────────────┐
 message + session ──►│      input preprocessing    │
                      │  media→text · geo→GeoJSON   │
                      └──────────────┬──────────────┘
                                     ▼
                      ┌─────────────────────────────┐
                      │  guardrail chain (pluggable)│  redaction, or a
                      └──────────────┬──────────────┘  blocked turn
                                     ▼
                      ┌─────────────────────────────┐
              ┌── no  │       onboarding gate       │
              │       └──────────────┬──────────────┘
              │                      │ needed (terms/persona missing)
              │                      ▼
              │       ┌─────────────────────────────┐
              │       │      welcoming agent        │ staged onboarding,
              │       │   (terms → persona stages)  │ one stage per turn
              │       └──────────────┬──────────────┘
              │                      │
              ▼                      ▼
 ┌─────────────────────────────────────────────────────┐
 │  summarization (every 6 turns)                      │
 │  → interaction assessment (satisfaction → persistence → │
 │    persona)                                         │
 │  → remediation cycle open? yes: retry + apology     │
 │                            no:  main agent + tools  │
 └────────────────────────────┬────────────────────────┘
                              ▼
              ┌─────────────────────────────┐
              │      finalize output        │  TTS, persistence,
              └─────────────────────────────┘  pending history
```

Stages in order:

1. **Input preprocessing** — images and audio are converted to text by
   dedicated media agents (descriptions/transcriptions are PII-redacted
   inline); geo upload files (`.zip/.kmz/.kml/.geojson`, optional `geo` extra)
   are converted to a single GeoJSON `File` via
   `services/geospatial/geojson_io.py`.
2. **Guardrail chain** (feature `guardrails`, pluggable) — the app's
   `DomainSpec.guardrails` run in list order over the input: each guard
   redacts sensitive spans (universal `EmailGuardrail`/`CardGuardrail` ship
   as opt-in builtins) or **blocks the turn** with a user-facing reply
   (agent never runs). Media-derived text (stage 1) and DPO/SFT persistence
   are sanitized through the same chain; the channel doors (WhatsApp
   `MessageContent`, Streamlit) redact through it too. An app declaring no
   guardrails redacts nothing — privacy is declaration-driven.
3. **Onboarding gate** — DB-backed check of persona completeness and, when
   the `terms-acceptance` feature is enabled, terms acceptance. When needed,
   the **welcoming agent** takes over the turn and runs the staged onboarding
   flow (terms → persona, or persona only), one stage per turn. With
   `first-contact` off the greeting and the persona meeting (name/role) are
   skipped; the terms stage still applies. With neither `first-contact` nor
   `terms-acceptance` enabled, the welcoming agent is never called.
4. **Summarization** (feature `summarization`) — a rolling summary refreshed
   every 6 turns (`SUMMARY_THRESHOLD`).
5. **Interaction assessment** (feature `interaction-assessment`) — the
   per-turn loop: a satisfaction agent evaluates the turn
   (`Effectiveness`: level 1–5 + `changed_topic`), persistence routes
   to the DPO/SFT branches (the `window_size` nested option gates the SFT
   trajectory window), and a persona agent conditionally updates the user
   profile. A frustration *without* a topic change opens a **remediation
   cycle**, which overrides the main agent's output with an apology and
   injects a retry instruction — see
   [Feedback & Fine-Tuning](/guide/feedback).
6. **Finalize output** — TTS synthesis (feature `tts`, Gemini TTS via
   `services/audio/tts.py`), then persistence: session state, run history, and
   the pending feedback history.

The main agent is built once per app: `_load_domain` imports your
`domain_spec`, `agents/build_agent.py` resolves its configuration from
`prompts/agents.yml`, injects skills, and hands the backend an `AgentSpec`.
Model fallback: a second, engine-agnostic `FallbackAgent` wraps the primary —
any exception from the primary triggers one retry with the fallback model.

## Interfaces, channels and gates

The codebase keeps three concepts apart:

- **Interfaces** (`semente/interfaces/`) — the *vocabulary*: contracts and
  schemas the model or orchestrator sees. Tool interfaces (MCP, native
  function calling, SDKs), agent interfaces (A2A cards and JSON-RPC
  contracts) and the harness API (session lifecycle, streaming, state
  snapshots).
- **Channels** (`semente/channels/`) — the *edge*: transport adapters that
  normalize a platform payload (WhatsApp, Instagram, Discord, webhooks,
  queues, sockets, terminal/IDE) into one harness input event, then format the
  reply on the way out. The harness never depends on a platform payload.
- **Gates** (`semente/gates/`) — the *governance* of the loop: where the
  harness pauses, blocks or transforms state. Permission/HITL, policy and
  safety (guardrails, prompt injection, DLP, peer allowlists), quality/eval
  and context/budget gates.

A turn crosses them in order: **channel → gate (input) → harness → gate
(action/output) → channel**. Folders that are reserved but not implemented
yet carry a `soon` marker.

Components are registered as instances (`build_app(channels=...,
interfaces=..., gates=...)`); the manifest and `DomainSpec` only enable or
disable their names.

## Package map

| Package | Responsibility |
|---|---|
| `semente/core/` | The `Harness` turn pipeline; engine-free types (`StepOutput`, `Session`, `SessionStore`) |
| `semente/agents/` | Agent factories: `build_agent`, welcoming, media, feedback, persona, summary |
| `semente/backends/` | The **engine port**: contract (`base.py`), registry, and the `agno`, `adk`, `bare` backends; `toolkit.py` is the engine-neutral tool-execution seam |
| `semente/interfaces/` | Contracts the model/orchestrator sees: A2A agent interface (`agents/a2a`), MCP tool interface (`tools/mcp`), and the always-on base HTTP API (`harness/`) |
| `semente/channels/` | Transport edge: WhatsApp (`messaging/`), Streamlit (`ui/`); other messaging adapters and event buses reserved |
| `semente/gates/` | Loop governance: policy guardrails (`policy/guardrails`); budget, permission and quality gates reserved |
| `semente/configs/` | Env config factory, prompts/i18n loader, first-run wizard, logging |
| `semente/domain/` | The customization seam: `DomainSpec`, demo domain |
| `semente/hooks/` | Tool middleware (hooks) shipped with the framework |
| `semente/tools/` | Native media/tool types, `@tool` decorator, `Calculator`, framework-owned tools (onboarding, persona, feedback, TTS shim, version) |
| `semente/database/` | SQLAlchemy session/records + models (users, feedback, sessions) |
| `semente/schemas/` | Pydantic state schemas (persona, interaction assessment, fine-tuning rows) |
| `semente/services/` | Plain services behind the agents: `audio/tts`, `geospatial/geojson_io`, `session_migration` |
| `semente/knowledge/` | Engine-neutral knowledge-base factory and search tool |
| `semente/property_sources/` | Engine-free contract for candidate property boundaries (`PropertySource`, `PropertyCandidate`), `buffer` source and registry |
| `semente/skills.py` | Engine-neutral SKILL.md loader (`load_skills`) with three access tools |
| `semente/cli/` | The `semente` command: `init`, `config`, `status`, `launch` |
| `semente/build.py` | `build_app(manifest, channels=, interfaces=, gates=)` — the programmatic entry point |

## The engine port

A backend owns exactly three things — model construction, agent construction,
and the run primitive — and nothing else:

```python
class EngineBackend(ABC):
    def build_agent(self, spec: AgentSpec) -> Agent: ...
    def supports(self, capability: str) -> bool: ...

class Agent(Protocol):
    def run(self, input: AgentInput) -> AgentTurn: ...
```

- **`AgentSpec`** carries name, instructions callable, tools, output schema,
  model (`ModelSpec`), `multimodal_in`, knowledge, and skills.
- **`AgentInput`** is text + images/audio (media parts) + files (also injected
  into tools declaring a `files` parameter) + session state.
- **`AgentTurn`** is content + optional media + `structured` (schema output) +
  `usage` + `metrics`.

Everything else — orchestration, sessions, prompts, knowledge, skills,
guardrails, channels — is Semente-owned and engine-free. Tools cross the seam
through `backends/toolkit.py` (hook chain, context injection, media bag,
schema), so a tool written once runs identically on every backend.

Registry resolution (`backends/registry.py`): the manifest `engine` field →
the `SEMENTE_ENGINE` env var → `agno` default. See
[Engines](/guide/engines) for the backend list and capability matrix.

## Extension points

| You want to customize | How |
|---|---|
| Tools, knowledge, skills, persona, instructions | `DomainSpec` — see [The Domain](/guide/domain) |
| Input safety (redaction/blocking) | `DomainSpec.guardrails` — see [Guardrails](/guide/guardrails) |
| Agent instructions, tool description texts, language | `prompts/` YAML files — see [Prompts & i18n](/guide/prompts) |
| App-level options | `semente.yaml` — see [Manifest Reference](/guide/manifest) |
| Per-tool validation | `@tool(tool_hooks=[...])` middleware — see `semente/hooks/tool_hooks.py` |
| The LLM engine | implement `EngineBackend` in `semente/backends/<name>/` and register it — see [Engines](/guide/engines) |
| A new channel | subclass `Channel` and pass it to `build_app(channels=[...])` — see [Channels](/guide/channels) |
| A new interface | subclass `Interface` and pass it to `build_app(interfaces=[...])` — see [Interfaces](/guide/interfaces) |
| A new gate | subclass `Gate` and pass it to `build_app(gates=[...])` — see [Gates](/guide/gates) |

## Entry points

| Surface | What | Notes |
|---|---|---|
| `semente` CLI | `init`, `config`, `status`, `launch` | `launch streamlit` for the dev chat UI; `launch --demo` for the built-in demo agent |
| `build_app(manifest_path, channels=, interfaces=, gates=)` | FastAPI ASGI app | Mounts the components enabled by the manifest/DomainSpec; run with `python main.py` |
| `get_harness(manifest_path, gates=)` | The cached pipeline | What channels call; `manifest_path` resolves from the argument, `SEMENTE_MANIFEST`, then `./semente.yaml` |
| `build_harness(manifest_path, gates=)` | A fresh pipeline | Same as `get_harness`, but never reads/writes the process cache |
## Observability

Every turn is tagged with a run id and instrumented stage by stage. See
[Logging & Observability](/architecture/logging) for the line format, levels,
files and environment variables.
