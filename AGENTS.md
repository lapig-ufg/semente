# AGENTS.md

Semente: a domain-neutral multi-agent chat framework (Python 3.12+, `uv`). Apps plug in via a **domain** (`DomainSpec` in `domain/__init__.py`) + **manifest** (`semente.yaml`). Full docs: `docs/` (see `docs/architecture/index.md` for the pipeline and package map).

## Commands

```bash
uv venv .venv && source .venv/bin/activate   # install: uv pip install -e ".[dev]"
.venv/bin/python -m pytest                   # all tests (hermetic, offline)
.venv/bin/python -m pytest tests/test_manifest.py -k name   # single test
```

- `tests/conftest.py` injects dummy `GOOGLE_API_KEY`/`OLLAMA_API_KEY` — tests build agents but never call an LLM. Don't rely on real API keys in tests.
- There is **no lint/typecheck/format config** — pytest is the verification step.

## Architecture rules (enforced, not just convention)

- **Domains must be engine-free.** Any `agno` import in `domain/` or `examples/` is a violation. All engine-specific code lives in `semente/backends/<engine>/`.
- **`examples/minimal-chat` is the single reference app.** Every major component (channel, interface, gate) gets **exactly one** example there — after the framework tests pass — for manual end-to-end verification. No parallel examples or multiple variants per component.
- **Components are registered in code, enabled by name.** Channels, interfaces and gates are passed as instances to `build_app(...)`; the manifest (`channels:`, `interfaces:`, `gates:`) and `DomainSpec` only enable/disable registered names. Never add a component by editing `build_app`.
- **Tools cross engines through `semente/backends/toolkit.py`** (hooks, context, media bag, schema). Write tools once with the `@tool` decorator; `tests/test_parity.py` pins the agno path and the shared seam to identical schema/output/media.
- Engine selection: manifest `engine` field → `SEMENTE_ENGINE` env → `agno` default (`semente/backends/registry.py`).

## Gotchas

- **`.env` is loaded from `Path.cwd()` at import time** (`semente/configs/config.py`) — run an app from its own directory (e.g. `cd examples/minimal-chat && semente launch streamlit`, with `SEMENTE_MANIFEST=semente.yaml`).
- Manifest path resolution: constructor arg → `SEMENTE_MANIFEST` env → `./semente.yaml`.
- Dependency pins are deliberate: `starlette<0.46` and `streamlit<1.53` avoid a conflict (see comment in `pyproject.toml`); don't bump them without resolving the fastapi 0.115.8 pin.
- Geospatial/features are optional extras: `gee`, `geo`, `knowledge` (needs pgvector/Postgres), `weather`. Core install works without them.

## Entry points

- `semente.core.harness.Harness` owns a full user turn; every async channel awaits `get_harness().arun(...)` (Streamlit uses the sync `run()` facade). Agent construction: `semente/agents/build_agent.py`; programmatic app assembly: `semente/build.py` (`build_app(manifest, channels=, interfaces=, gates=)` → FastAPI ASGI).
- `semente` CLI (`semente/cli/`): `init`, `feature <name> --enable|--disable`, `channel <name> --enable|--disable`, `provider`, `status`, `launch streamlit|whatsapp [--demo]`, `mcp --url`. Toggling edits the manifest only; API keys go to `.env` via `provider key`.
- `semente/features/`: generic feature (ROI) CRUD. Manifest `feature_types` + `geo_files` (unrelated to the `features:` toggles) add CRUD tools and a `<feature_types>` description to the agent (`_with_features` in `build_agent.py`); the ROI hook is `@feature_source` over a `PropertySource`. See `docs/guide/features.md`.

## Docs site

VitePress in `docs/` (`npm install && npm run dev`); deploys to GitHub Pages on push to `main` (the only CI workflow — tests are not run in CI).