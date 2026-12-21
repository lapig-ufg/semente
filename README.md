# Semente 🌱

**Semente** is a multi-agent AI chat framework for land use and agriculture.
It was extracted from [Pasto Legal](https://github.com/lapig-ufg/pasto-legal)
(LAPIG/UFG) — an AI assistant that delivers satellite-based pasture diagnostics
to Brazilian ranchers over WhatsApp.

Semente keeps the domain-neutral engine (multi-agent pipeline, WhatsApp +
Streamlit channels, persona/feedback loop, PII guardrails, i18n prompts, TTS)
and lets you grow a new land-use assistant by supplying a **domain** — tools,
knowledge base, skills, and prompts.

> *Pasto Legal was the first seed.*

📖 **Full documentation:** https://semente.lapig.ufg.br (source in [`docs/`](docs/)).

🤖 **For AI agents:** machine-readable docs at
[`/llms.txt`](https://lapig-ufg.github.io/semente/llms.txt) (index) and
[`/llms-full.txt`](https://lapig-ufg.github.io/semente/llms-full.txt) (everything
in one file). Every page is also available as plain Markdown by appending `.md`.

---

## Quickstart — deploy the Toy App

The **Toy App** (`examples/minimal-chat/`) is the minimal Semente app: one `echo`
tool, no knowledge base. Use it to verify the framework boots, then copy it as
the starting point for your own app.

### 1. Prerequisites

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) (or pip)
- A Google Gemini API key (or [Ollama](https://ollama.com) for local models)

### 2. Install

```bash
git clone https://github.com/lapig-ufg/semente.git
cd semente
uv venv .venv && source .venv/bin/activate
uv pip install -e .
```

### 3. Configure

```bash
cd examples/minimal-chat
cp .env.example .env
# edit .env → set GOOGLE_API_KEY=your-gemini-api-key
```

### 4. Run (Streamlit)

```bash
export SEMENTE_MANIFEST=semente.yaml
semente launch streamlit
```

Open **http://localhost:8501** and chat — the Echo assistant replies
`Echo: <your message>`.

### 5. Deploy to production (WhatsApp)

```python
# main.py
from semente.build import build_app

app = build_app("semente.yaml")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=3000, reload=True)
```

```bash
python main.py          # FastAPI WhatsApp webhook on :3000
ngrok http 3000         # expose it, then set the WhatsApp webhook URL
```

Every app also exposes the always-on base API under `/v1` (`/v1/health`,
`/v1/runs`, `/v1/users/{user_id}/session_state`). See the
[Base API](docs/guide/api.md) guide.

Requires `WHATSAPP_*` and `VALKEY_*` env vars (see `.env.example` and the
[deployment guide](docs/deployment/toy-app.md)).

---

## How it works

```
User (WhatsApp / Streamlit)
        │
        ▼
   Semente pipeline (the Harness)
   ├── Input step (media → text, geo → GeoJSON)
   ├── PII guardrail
   ├── Onboarding check (terms + persona)
   ├── Summarization, feedback loop, then your agent
   ├── Remediation (apology instead of a frustrated answer)
   └── Output step (TTS)
        │
        ▼
   Your domain (tools, knowledge, skills, prompts)
```

You write two things:

**`domain/__init__.py`** — your domain:

```python
from semente import tool
from semente.domain import DomainSpec

@tool(description="Echo the given message back to the user.")
def echo(message: str) -> str:
    return f"Echo: {message}"

domain_spec = DomainSpec(name="My App", tools=[echo])
```

**`semente.yaml`** — your manifest:

```yaml
name: my-app
domain_module: domain
channels: [streamlit]
```

## Manifest reference

```yaml
name: my-app                 # app name
language: pt-BR              # optional; loads prompts/<lang>/ if present
domain_module: domain        # import path exposing `domain_spec`
prompts_dir: domain/prompts  # optional; explicit prompts dir
engine: agno                 # agno (default) | adk | bare
channels: [streamlit]        # enabled channels (streamlit, whatsapp, custom)
interfaces: []               # enabled agent-facing interfaces (a2a, custom)
gates: []                    # enabled gates registered by build_app
features:                    # booleans default to true
  tts: true                  # TTS tool on the welcoming agent
  interaction-assessment: true  # satisfaction/persona loop + remediation; or
                             # {enable: true, window_size: 5} (DPO/SFT capture)
  summarization: true        # rolling conversation summary
  guardrails: true           # pluggable input guardrails (see Guardrails doc)
property_sources: [buffer]   # optional; property source keys (see docs/guide/property-sources.md)
models:                      # optional override of env-var model config
  primary: { provider: google, id: gemini-3.5-flash-lite }
  fallback: { provider: ollama, id: gemma4:31b-cloud }
```

Model config defaults to `.env` vars (`PRIMARY_MODEL_PROVIDER`,
`PRIMARY_MODEL_ID`, `FALLBACK_*`); the manifest `models` block overrides them.
The `engine` field (or `SEMENTE_ENGINE` env var) swaps the agent engine — see
[Engines](docs/guide/engines.md).

## Contributing

`main` only accepts changes through pull requests, and **every merge to `main`
publishes a release**. The PR title therefore drives the next version number.

### PR title

Start the title with one of three markers (case-insensitive), followed by a
space and a short summary:

| Title | Next version |
|---|---|
| `major: Replace the workflow engine` | `X+1.0.0` |
| `minor: Add the A2A channel` | `X.Y+1.0` |
| `patch: Fix the CLI help typo` | `X.Y.Z+1` |

The `Validate PR title` check fails on any other title and keeps the merge
button disabled. Reviewers can still approve a malformed PR — the check gates
merging, not reviewing.

### Release notes

Fill in the `## Release notes` section pre-filled by the PR template. Its
bullets become the GitHub release body. If the section is empty, the text after
the marker is used instead.

### What happens on merge

1. The **Release** workflow reads the marker from the merge commit message.
2. It bumps `pyproject.toml`, `semente/__init__.py` and `uv.lock`, commits
   `chore(release): X.Y.Z`, and pushes the tag `vX.Y.Z`.
3. It publishes the GitHub release with your notes.

Do not edit the version files by hand: the workflow owns them and rewrites
them from the latest tag on every merge.

### Merging

Use **Create a merge commit** or **Squash and merge**. **Rebase and merge** is
disabled because it drops the PR title from the commit on `main`, which is
where the release workflow reads it.

## Documentation

| Page | Content |
|---|---|
| [Getting Started](docs/guide/getting-started.md) | Install + first app |
| [The Domain](docs/guide/domain.md) | `DomainSpec` reference |
| [Guardrails](docs/guide/guardrails.md) | Pluggable input safety (redact/block) |
| [Domain API](docs/guide/domain-api.md) | The engine-free import surface |
| [Manifest Reference](docs/guide/manifest.md) | Every `semente.yaml` option |
| [Property Sources](docs/guide/property-sources.md) | Contract for candidate property boundaries |
| [Features](docs/guide/features.md) | Generic ROI CRUD, custom attributes, geo files as sources |
| [CLI Reference](docs/guide/cli.md) | `init`, `feature`, `channel`, `provider`, `status`, `launch` |
| [Feedback & Fine-Tuning](docs/guide/feedback.md) | DPO/SFT capture loop |
| [Prompts & i18n](docs/guide/prompts.md) | YAML prompts + localization |
| [Channels](docs/guide/channels.md) | WhatsApp + Streamlit |
| [Engines](docs/guide/engines.md) | agno / adk / bare backends |
| [Architecture](docs/architecture/index.md) | Harness pipeline + package map |
| [Deploy the Toy App](docs/deployment/toy-app.md) | Full deployment walkthrough |
| [Pasto Legal](docs/showcase/pasto-legal.md) | The first seed, as a showcase |

Build the docs site locally:

```bash
cd docs
npm install
npm run dev     # http://localhost:5173
```

## License

GPL-3.0-or-later. Semente is a derivative of Pasto Legal (LAPIG/UFG) and must
remain open. See `LICENSE`.
