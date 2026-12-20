# Interfaces × Gates × Channels — work log

> **Temporary branch artifact.** Delete this file before merging
> `feat/interfaces-gates-channels` into `develop`.
> Keep it to decisions and state, not a diary.

## Why this branch

Today "interface" means everything under `semente/interfaces/`, and "channel"
means a name in `manifest.channels`. The two vocabularies overlap and the
wiring is hard-coded:

- `build_app()` (`semente/build.py`) has an `if "whatsapp"` / `if "a2a"` ladder.
- `semente/cli/launcher.py` hard-codes `LAUNCHABLE_INTERFACES = ["streamlit"]`
  and `CHANNEL_INTERFACES = ["whatsapp", "a2a"]`.
- `semente/cli/channel_cmd.py` keeps a third copy of the channel list.

Goal: name the three concepts explicitly, keep them in separate packages, and
make room for app-defined surfaces.

## The three concepts

- **Interfaces** — the agent's *vocabulary*: contracts/schemas the model or
  orchestrator sees. Tool interfaces (MCP, native function calling, SDKs),
  agent interfaces (A2A cards + JSON-RPC contracts), harness API (sessions,
  token streaming, state snapshots).
- **Channels** — the I/O *edge*: transport adapters that normalize a platform
  payload (WhatsApp, Instagram, Discord, webhooks, queues, sockets,
  terminal/IDE) into one harness input event, and format the reply on the way
  out. The harness core never depends on a platform payload.
- **Gates** — *governance* of the loop: where the harness pauses, blocks or
  transforms state. Permission/HITL, policy & safety (guardrails, prompt
  injection, DLP, peer allowlists), quality/eval and context/budget gates.

Turn order: **channel → gate (input) → harness → gate (action/output) →
channel**.

## Working rules

- **`examples/minimal-chat` is the single reference implementation.** Every
  major component (channel, interface, gate) gets **exactly one** example
  there — added after the framework tests pass — so it can be verified
  manually end-to-end. No second example app, no multiple variants per
  component.

## Layout (current)

```
semente/
├── interfaces/                 # contracts / vocabulary
│   ├── base.py                 # Interface contract (mount)
│   ├── agents/a2a/             # implemented — A2A server + Agent Card
│   ├── tools/mcp/              # implemented — remote A2A agent as one MCP tool
│   └── harness/                # implemented — always-on /v1 HTTP API
├── channels/                   # I/O edge
│   ├── base.py                 # Channel contract (mount)
│   ├── messaging/whatsapp/     # implemented
│   ├── ui/streamlit/           # implemented — dev chat + debug panel
│   └── events/                 # soon — queues, webhooks, sockets, terminal
└── gates/                      # governance
    ├── base.py                 # Gate contract + GateChain + phases
    ├── policy/guardrails/      # implemented — pluggable PII redaction/blocking
    ├── permission/             # soon — HITL approvals
    ├── quality/                # soon — schema/grounding/evals
    └── budget/                 # soon — turns/tokens/cost/sandbox

examples/minimal-chat/app/
├── channels.py                 # SimpleChannel: POST /simple/run + GET /simple/session/{id}
└── gates.py                    # custom MaxLengthGate
```

Only the **major concept folders** are scaffolded. Specific adapters
(Instagram, Discord, ...) are not created until there is a use case; they will
live inside their category. The unimplemented categories carry a single
`soon` file at the category root, with no `__init__.py`, stating the planned
scope.

## Legacy → new mapping

| Before | After |
|---|---|
| `semente/interfaces/a2a/` | `semente/interfaces/agents/a2a/` |
| `semente/interfaces/mcp/` | `semente/interfaces/tools/mcp/` |
| `semente/interfaces/whatsapp/` | `semente/channels/messaging/whatsapp/` |
| `semente/interfaces/streamlit/` | `semente/channels/ui/streamlit/` |
| `semente/guardrails/` | `semente/gates/policy/guardrails/` |
| `tests/interfaces/test_whatsapp_media_filter.py` | `tests/channels/…` |
| `tests/guardrails/test_guardrails.py` | `tests/gates/policy/…` |

## Decisions

1. **A2A is an interface, not a channel** (agent contract). **MCP is a tool
   interface** (outbound wrapper around a remote agent). WhatsApp and
   Streamlit are channels (messaging / local UI).
2. **Guardrails are a policy gate**: moved to `gates/policy/guardrails/`.
   The old `semente.guardrails` shim was removed in the final cleanup; the
   canonical path is the only import path.
3. **Placeholders use `soon` at the category root** — one marker per reserved
   major folder (`interfaces/harness`, `channels/events`, `gates/{permission,
   quality,budget}`). No speculative leaf folders; new adapters appear only
   when there is a use case. Placeholder folders have no `__init__.py`.
4. **Tests mirror the packages** (`tests/interfaces`, `tests/channels`,
   `tests/gates/policy`).
5. **The manifest vocabulary is split.** `channels:`, `interfaces:` and
   `gates:` are independent enable/disable lists. `a2a` is migrated from
   `channels` to `interfaces` on load (with a warning); `semente channel` no
   longer lists it.
6. The MCP stdio server stays callable as `semente mcp`; only its import path
   changed.
7. **Components are registered in code, enabled by name.** `build_app` takes
   `channels=[...]`, `interfaces=[...]`, `gates=[...]`; the manifest and
   `DomainSpec.{channels,interfaces,gates}` only select names. Empty = no
   restriction for that layer; when both layers list names, the component must
   be in both (intersection). Registered-but-disabled is inert.
8. **Gates run at `INPUT` and `OUTPUT`.** Input runs before guardrails and may
   block/rewrite; output runs after reply assembly/TTS and before persistence,
   clearing media on block and audio on rewrite. Tool/permission gates are a
   later phase.
9. **Contracts are ABCs** (`Channel`, `Interface`, `Gate`); built-ins
   (`Whatsapp`, `A2A`) implement them. `build_app` rejects non-instances and
   objects that don't implement the contract.
10. **Manifest names fall back to built-ins.** If a manifest name has no
    explicit instance, `components.with_builtins` imports it lazily from the
    built-in registry (`whatsapp`, `a2a`). Explicit instances win; unknown
    names warn. There are no built-in gates; gate instances are always passed
    in code.
11. **The base HTTP API is always mounted.** `build_app` mounts
    `HarnessAPI` under `/v1` before user channels/interfaces:
    `GET /health`, `POST /runs` (sync, 201, completed), and
    `GET /users/{user_id}/session_state`. It is not controlled by
    manifest/DomainSpec toggles. Optional Bearer auth via
    `SEMENTE_API_KEY`; if unset, log a warning and keep it open.
12. **`/v1` errors use one envelope** (`code`, `message`, `details`) scoped to
    the prefix; other routes keep FastAPI defaults.
13. **Runs share their log id with the API.** `StepOutput.run_id` /
    `Harness.run(run_id=...)` carry the id; `/runs` generates it and returns
    it as `id`.
14. **The pipeline is async-first.** `Harness.arun` is canonical;
    `Harness.run` is the sync facade used by Streamlit. WhatsApp, A2A and the
    base API await `arun`. Engine adapters expose `run`/`arun` pairs;
    `to_thread` is reserved for DB, geo, TTS and sync-only tools/agents.

## Verification (current)

- `pytest`: **449 passed, 1 skipped** — the old feedback-DPO failures were
  caused by the stale local `tmp/agno.db` schema; removing the generated
  runtime data and recreating it fixed them.
- `scripts/check_domain_purity.sh`: pass.
- `scripts/check_backends.sh`: pass (agno/adk/bare).
- Real build smoke (`examples/minimal-chat`, dummy key): `build_app` mounted
  `/simple/run` and `/simple/session/{user_id}`, with `gates=max-length`.

## Next steps

1. **Tool/permission gates** — fire a gate from the tool-execution seam
   (`backends/toolkit.py`) so HITL approvals can block a destructive call.
2. **Optional import-string registration** — let the manifest name a
   `module:attr` factory for components not passed in code (today components
   must be registered by `build_app`).
3. **Launcher channels** — decide whether Streamlit adopts the `Channel`
   contract (it remains a `semente launch` script for now).
4. Implement the reserved categories when they have a use case (event bus,
   quality/budget gates).

## Change log

### 2026-12-20 — branch opened

- Created `feat/interfaces-gates-channels` from `develop` (eadf54b).
- Inventoried the current interface/channel wiring.

### 2026-12-20 — three-package restructure

- Created `semente/channels/` and `semente/gates/`; reorganized
  `semente/interfaces/` into `agents/`, `tools/`, `harness/`.
- Moved the five existing modules per the mapping above (git renames, history
  preserved).
- Added a `soon` marker at the root of each reserved major folder.
- Added the `semente.guardrails` compatibility shim.
- Updated all imports (framework, tests, examples) and docs paths
  (`docs/architecture`, `docs/guide/channels`, guardrail guides, EN + PT).
- Moved tests to mirror the new packages.

### 2026-12-20 — pruned speculative placeholders

- Removed the per-adapter/per-transport placeholder folders (Instagram,
  Discord, webhooks/queues/sockets/terminal, prompt-injection/DLP/peers).
- Kept one `soon` per reserved **major** folder: `interfaces/harness`,
  `channels/events`, `gates/permission`, `gates/quality`, `gates/budget`.
- Updated the layout and decisions here; no API changes.

### 2026-12-20 — component contracts + registration

- Added `semente/channels/base.py`, `semente/interfaces/base.py`,
  `semente/gates/base.py` (`Gate`, `GateChain`, `GatePhase`, `GateContext`,
  `GateResult`).
- `build_app(manifest_path, channels=..., interfaces=..., gates=...)` registers
  instances; the `if "whatsapp"/"a2a"` ladder is gone.
- `Whatsapp` implements `Channel`; `A2A` implements `Interface`; both bind the
  harness at mount time.
- `Manifest` gained `interfaces:`/`gates:` and migrates legacy `a2a` entries
  from `channels`; `DomainSpec` gained name-only `channels`/`interfaces`/
  `gates` toggles. Selection lives in `semente/components.py`.
- `Harness` runs `INPUT`/`OUTPUT` gates; `build_harness()` is the uncached
  factory and `get_harness(gates=...)` bypasses the cache when gates are given.
- Added the single minimal-chat example: `app/channels.py` (two routes) and
  `app/gates.py` (`MaxLengthGate`), wired in `main.py`.
- Split `channels:`/`interfaces:` in the CLI catalog and docs (EN + PT),
  added `docs/guide/{gates,interfaces}.md` and the sidebar entries.

### 2026-12-20 — built-in import fallback

- Added `BUILTIN_COMPONENTS` + `import_builtin`/`with_builtins` to
  `semente/components.py`.
- `build_app` now imports built-in channels/interfaces for manifest names not
  passed explicitly; `build_harness` does the same for gates.
- Promoted `MaxLengthGate` to a built-in (`gates/budget/max_length.py`,
  registered as `max-length`); minimal-chat now enables it through the
  manifest without passing a gate instance.
- Added tests for built-in lookup, explicit precedence, and manifest-only
  interface/channel mounting; docs updated (EN + PT).

### 2026-12-20 — max-length back to the example

- Removed the built-in `MaxLengthGate` and the `max-length` registry entry;
  `gates/budget/` is reserved again (`soon`).
- Restored `examples/minimal-chat/app/gates.py` as a custom gate, passed in
  `main.py` and enabled by name in the manifest/DomainSpec.
- The built-in fallback remains for channels (`whatsapp`) and interfaces
  (`a2a`); the gates registry is empty until a gate is promoted.
- Updated tests and EN/PT docs.

### 2026-12-20 — base HTTP API (`/v1`)

- Implemented `semente/interfaces/harness/` as the always-on base API:
  `HarnessAPI`, Pydantic schemas, base64 media conversion, error envelope.
- `build_app` mounts it before channels/interfaces; `/v1` is reserved.
- Routes: `GET /health`, `POST /runs` (sync, 201), and
  `GET /users/{user_id}/session_state`.
- Optional Bearer auth via `SEMENTE_API_KEY`; warning + open when unset.
- Added `StepOutput.run_id` and `Harness.run(run_id=...)` so API ids match logs.
- Added `tests/interfaces/test_harness_api.py` and the always-mounted
  assertion in `tests/test_build.py`.
- Added `docs/guide/api.md` (EN + PT), sidebar entries, and updated the
  architecture/interfaces/manifest docs.

### 2026-12-20 — async pipeline

- Added `semente/async_utils.py` (`run_sync`, `maybe_await`, `arun_agent`,
  `arun_harness`, `aget_session_state`).
- `Harness.arun` is now the canonical pipeline; `Harness.run` is the sync
  facade (Streamlit). `aget_session_state` added.
- Engine port gained async methods: Agno `agent.arun`, ADK `run_async`, bare
  `MyAgent.arun` + provider `agenerate`, `FallbackAgent.arun`, toolkit
  `arun_tool`, TTS `agenerate_speech`.
- WhatsApp, A2A and the base API await the async harness; the channel-level
  `to_thread`/`run_in_threadpool` calls are gone.
- Blocking DB/geo/TTS/sync-only tools use `asyncio.to_thread`.
- Added `tests/test_async.py` (parity, facade, fallback, bare async) and made
  the API/A2A fakes async; updated input-preprocessing and feedback tests.

### 2026-12-20 — legacy cleanup

- Removed the `semente.guardrails` shim, the empty `semente.models` package,
  and the stale `nodes/`/`steps/`/`workflows/` pycache directories.
- Removed the untracked `examples/echo_domain` leftover and generated
  caches/logs/tmp.
- Removed the legacy manifest aliases (`pii_guardrail`, `feedback`,
  `feedback_workflow`, `interaction_assessment`, `terms_acceptance`, and
  `a2a` under `channels`) plus their tests/docs.
- Rewrote the Streamlit debug extractors around the current `StepOutput`
  (`extract_turn_debug_data`) and dropped workflow-era tabs/fields.
- Cleaned stale workflow/orchestrator wording and missing doc references.

## Before merge

- [ ] Delete this file.
- [ ] Manual minimal-chat pass: `python main.py`, then `POST /simple/run` (short + long message) and `GET /simple/session/{user_id}`; also `GET /v1/health`, `POST /v1/runs`, `GET /v1/users/{user_id}/session_state`.
- [ ] `.venv/bin/python -m pytest` shows no *new* failures.
- [ ] `scripts/check_backends.sh` and `scripts/check_domain_purity.sh` pass.
