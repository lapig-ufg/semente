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
│   ├── agents/a2a/             # implemented — A2A server + Agent Card
│   ├── tools/mcp/              # implemented — remote A2A agent as one MCP tool
│   └── harness/                # soon — session API, streaming, snapshots
├── channels/                   # I/O edge
│   ├── messaging/whatsapp/     # implemented
│   ├── ui/streamlit/           # implemented — dev chat + debug panel
│   └── events/                 # soon — queues, webhooks, sockets, terminal
└── gates/                      # governance
    ├── policy/guardrails/      # implemented — pluggable PII redaction/blocking
    ├── permission/             # soon — HITL approvals
    ├── quality/                # soon — schema/grounding/evals
    └── budget/                 # soon — turns/tokens/cost/sandbox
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
2. **Guardrails are a policy gate**: moved to
   `gates/policy/guardrails/`. `semente.guardrails` stays as a thin
   compatibility shim (re-exports the same objects), so existing domains and
   docs keep working. New code uses the canonical path.
3. **Placeholders use `soon` at the category root** — one marker per reserved
   major folder (`interfaces/harness`, `channels/events`, `gates/{permission,
   quality,budget}`). No speculative leaf folders; new adapters appear only
   when there is a use case. Placeholder folders have no `__init__.py`.
4. **Tests mirror the packages** (`tests/interfaces`, `tests/channels`,
   `tests/gates/policy`).
5. **Manifest/CLI vocabulary is unchanged in this phase.** `manifest.channels`
   is still the flat list and still carries `a2a`; `semente channel` /
   `semente launch` behave exactly as before. The code moved, the contract did
   not — splitting the manifest and the CLI is the next phase (see below).
6. The MCP stdio server stays callable as `semente mcp`; only its import path
   changed.

## Verification (after restructure)

- `pytest`: **391 passed, 10 failed, 1 skipped** — identical to the baseline
  taken at branch start. The 10 failures are pre-existing on `develop`:
  9 in `tests/agent/test_feedback_dpo_flow.py` and the stale
  `tests/test_cli_channel.py::test_catalog` (expects the pre-A2A catalog).
- `scripts/check_domain_purity.sh`: pass.
- `scripts/check_backends.sh`: pass (agno/adk/bare).
- Import smoke: new channel/interface/gate paths + `semente.guardrails` shim.

## Next steps

1. **Split the manifest vocabulary** — `channels:` vs `interfaces:` (or one
   map with `kind:`), with a migration for existing manifests that list
   `a2a` under `channels`. Update `semente channel` (A2A is no longer a
   channel) and `semente launch` naming.
2. **Registry instead of `if` ladders** — one `Channel` contract
   (raw payload → normalized harness input) and one `Interface` contract;
   `build_app`/CLI read a registry (manifest `module:attr` + built-ins), so an
   app can add a surface without editing framework code.
3. **Gate contract and hook points** — input / tool-action / output hooks in
   the harness; eventually move the onboarding/terms gate out of `Harness`.
4. Implement the reserved categories when they have a use case (event bus,
   permission gate, quality/budget gates).
5. Drop the `semente.guardrails` shim after a deprecation window.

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

## Before merge

- [ ] Delete this file.
- [ ] Decide what to do with the 10 pre-existing test failures (fix here or confirm they land separately).
- [ ] `.venv/bin/python -m pytest` shows no *new* failures.
- [ ] `scripts/check_backends.sh` and `scripts/check_domain_purity.sh` pass.
- [ ] Docs: package maps and channel/guardrail paths (done); add CLI/manifest
      changes if phase 2 lands here.
- [ ] Remove the guardrails shim? Only if a deprecation plan replaces it.
