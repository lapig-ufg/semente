# Channels

Semente ships two channels — **WhatsApp** (production, for end users) and
**Streamlit** (development, for debugging) — and one **A2A** agent interface
(agent-to-agent). Channels and the interface all run the same Harness; their
code lives under `semente/channels/` and `semente/interfaces/` respectively.

## Streamlit

The Streamlit UI is a chat interface with a debug panel (session state, agent
routing, tool calls, metrics).

```bash
export SEMENTE_MANIFEST=semente.yaml
semente launch streamlit
```

Or run the script directly:

```bash
streamlit run "$(python -c 'import semente, pathlib; print(pathlib.Path(semente.__file__).parent / "channels/ui/streamlit/streamlit_webapp.py")')"
```

## WhatsApp

The WhatsApp channel is a FastAPI webhook for the
[WhatsApp Business API](https://developers.facebook.com/docs/whatsapp/cloud-api).
It handles:

- Webhook signature verification
- Media download (images, audio, video)
- Message **debouncing** (Valkey/Redis) — coalesces rapid messages
- Long-response **chunking** — splits `[PAUSA]`-tagged replies into paced blocks
- Typing indicators

### Entry point

```python
# main.py
from semente.build import build_app

app = build_app("semente.yaml")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=3000, reload=True)
```

```bash
python main.py
```

### Required environment

| Variable | Description |
|---|---|
| `WHATSAPP_ACCESS_TOKEN` | Cloud API access token |
| `WHATSAPP_VERIFY_TOKEN` | Webhook verification token |
| `WHATSAPP_PHONE_NUMBER_ID` | Phone number id |
| `WHATSAPP_APP_SECRET` | App secret (signature validation) |
| `VALKEY_HOST` / `VALKEY_PORT` / `VALKEY_DB` | Valkey/Redis for debouncing (prod) |

### Exposing locally with ngrok

```bash
ngrok config add-authtoken <AUTH>
ngrok http 3000
```

Point the WhatsApp webhook URL at the ngrok HTTPS URL.

### Location pins

When a user sends a location pin, the channel turns it into a message for the agent. By default
it is the fixed text `I want to register my property at coordinates Lat: <lat> Long: <lon>.`

To make a pin register a feature of a type you choose, through a `FeatureSource` you choose
(see [Features](/guide/features) and [Property sources](/guide/property-sources)), set it
in the manifest:

```yaml
feature_types:
  farm:
    description: A rural property registered by the user
    attributes:
      owner_name: {type: str, required: true}
whatsapp:
  location_pin:
    source: plots        # a registered FeatureSource key (@feature_source, geo_files, buffer, ...)
    feature_type: farm   # optional when exactly one feature type is declared
```

or with parameters, which win over the manifest:

```python
from semente.build import build_app
from semente.channels.messaging.whatsapp import Whatsapp

app = build_app(
    "semente.yaml",
    channels=[Whatsapp(location_source="plots", location_feature_type="farm")],
)
```

What happens on a pin:

1. The pin becomes a message that tells the agent to call `create_feature` with that
   `feature_type`, the coordinates and `source="plots"`. The agent runs through the whole
   harness pipeline (terms acceptance, onboarding gates, guardrails, history); the channel
   does not create features on its own.
2. `create_feature` with a `source` asks **only that source** for the polygon at the point.
   The pin's source is allowed even if it is not in `property_sources`; for any other source the tool only
   accepts the ones that are enabled there.

Validated at startup (`build_app` raises a `ValueError` with the reason otherwise):

- the source must be registered (the message lists the registered keys);
- `feature_types` must be declared in `semente.yaml`;
- `feature_type` must be declared, or omitted when exactly one type exists.

A source that is registered but not listed in `property_sources` only logs a warning.
Without `whatsapp.location_pin` and without parameters, nothing changes.

The pin's `source` is an instruction to the model plus a server-side restriction of the lookup; it is not a
security boundary beyond the source allowlist of the `create_feature` tool (enabled sources plus the pin's
source). Coordinates are checked before they reach the agent: they must be finite numbers within
+-90/+-180, otherwise the pin is dropped with a warning and the user gets "could not read that location".

**Testing a pin without WhatsApp.** The text the agent receives is built by plain functions, so you can check
your configuration and your localized texts with no webhook, Valkey or Meta account:

```python
import importlib
import sys

sys.path.insert(0, ".")  # run it from the app directory (the one with semente.yaml)

from semente.channels.messaging.whatsapp.helpers import extract_message_content
from semente.channels.messaging.whatsapp.location import resolve_location_pin, validate_location_texts
from semente.configs.prompts import set_prompts_dir
from semente.features import configure
from semente.manifest import Manifest

manifest = Manifest.load("semente.yaml")
importlib.import_module(manifest.domain_module)  # registers your FeatureSources
configure(manifest)  # registers the geo_files sources, such as `plots`
prompts = manifest.prompts_dir or (f"prompts/{manifest.language}" if manifest.language != "en" else None)
if prompts:
    set_prompts_dir(prompts)  # use the app's language texts, as the harness does

validate_location_texts()  # the hooks.yml templates only use valid placeholders
pin_cfg = manifest.whatsapp["location_pin"]
pin = resolve_location_pin(pin_cfg["source"], pin_cfg.get("feature_type"), manifest)

message = {"type": "location", "location": {"latitude": -16.6, "longitude": -49.2}}
print(extract_message_content(message, pin).text)
```

The recipe loads the manifest's domain and geo files first (a `geo_files` source such as `plots` only exists
after `configure(manifest)`), and selects the app's language texts, so a `language: pt` app prints its
localized text.

Passing `Whatsapp(location_source=...)` to `build_app(channels=[...])` only takes effect when `whatsapp` is
also listed under `channels:` in `semente.yaml`; otherwise the channel stays inert and `build_app` logs a warning.

To exercise the real webhook locally (`curl` against `/whatsapp/webhook`), set
`WHATSAPP_SKIP_SIGNATURE_VALIDATION=true`; it disables the signature check, so use it only on your machine.
The webhook also needs Valkey/Redis for debouncing.

Placeholders available in the pin texts: `location_pin_default` accepts `{latitude}` and `{longitude}`;
`location_pin_feature` accepts `{latitude}`, `{longitude}`, `{feature_type}`, `{feature_description}` and
`{source}`. Format specs are allowed (`{latitude:.4f}`, `{longitude:>10}`) and `{{`/`}}` escape braces. Anything
else (an unknown name, `{}`, `{0}`, or attribute access such as `{latitude.x}`) makes startup fail with the list
of valid ones.

The texts live in the `whatsapp` group of [`hooks.yml`](/guide/prompts#hooks-yml), so they can be
localized. For example, in `prompts/pt/hooks.yml`:

```yaml
whatsapp:
  location_pin_default: "Quero cadastrar minha propriedade nas coordenadas Lat: {latitude} Long: {longitude}."
  location_pin_feature: |
    Enviei um pino de localização em Lat: {latitude} Long: {longitude}. Cadastre como "{feature_type}"
    ({feature_description}): chame create_feature com feature_type="{feature_type}",
    latitude={latitude}, longitude={longitude} e source="{source}".
```

## A2A

The A2A interface exposes the agent over the
[Agent2Agent protocol](https://a2a-protocol.org), so other agents (any
framework) can discover and call it. It goes through the same Harness as the
channels, so guardrails, summarization and sessions all apply.

Enable it in the manifest and run the FastAPI entry point:

```yaml
interfaces: [a2a]
```

```bash
python main.py
```

| Endpoint | Purpose |
|---|---|
| `GET /.well-known/agent-card.json` | Agent Card (discovery). `/.well-known/agent.json` also works |
| `POST /a2a` | JSON-RPC 2.0 endpoint |

```bash
curl -s http://localhost:3000/a2a -H 'Content-Type: application/json' -d '{
  "jsonrpc": "2.0", "id": 1, "method": "message/send",
  "params": {"message": {
    "kind": "message", "role": "user", "messageId": "m1",
    "parts": [{"kind": "text", "text": "What is the Harness?"}]
  }}
}'
```

The reply is a `message` with a text part and a `contextId`. Send the same
`contextId` back to continue the conversation (it maps to the Semente
session).

**Scope.** Text only. `message/stream` returns `-32004` (unsupported);
`tasks/get`, `tasks/cancel` and `tasks/resubscribe` return `-32001`
(no tasks — replies are immediate messages). Unknown methods return `-32601`;
malformed input returns `-32700`/`-32600`/`-32602`; a Harness failure
returns `-32603` without leaking details.

The Agent Card is built from the manifest `name` and the optional
[`a2a` block](/guide/manifest#a2a-agent-card).

| Variable | Purpose |
|---|---|
| `A2A_API_KEY` | If set, `POST /a2a` requires `Authorization: Bearer <key>` or `X-API-Key`. The card stays public and advertises the scheme |
| `A2A_PUBLIC_URL` | Public base URL written in the card (set it behind a proxy/ngrok) |

### Use it as an MCP tool

`semente mcp` wraps **any** A2A agent as a single
[MCP](https://modelcontextprotocol.io) tool, so MCP clients (Claude Desktop,
Cursor, ...) can ask it questions. It is a stdio server that forwards each call
to the agent's `POST /a2a`; the tool is named after the Agent Card
(`ask_<name>`) and keeps one conversation per server process.

```bash
pip install 'semente-agents[mcp]'
semente mcp --url http://localhost:3000
```

```json
{
  "mcpServers": {
    "groot": {
      "command": "semente",
      "args": ["mcp", "--url", "http://localhost:3000"]
    }
  }
}
```

| Option | Purpose |
|---|---|
| `--url` | Base URL of the A2A agent (required) |
| `--name` | Tool/agent name (default: the Agent Card name) |
| `--api-key` | Bearer key (default: `A2A_API_KEY`) |

The tool takes `message` and an optional `context_id` to pick another
conversation.

## Adding a channel

A channel is an edge adapter: it mounts transport routes on the ASGI app and
awaits `harness.arun(...)`. Implement the `Channel` contract and register the
instance with `build_app`:

```python
from semente.channels import Channel


class MyChannel(Channel):
    type = "my-channel"

    def mount(self, app, *, harness, manifest):
        @app.post("/my-channel")
        async def receive(payload: dict):
            result = await harness.arun(
                user_id=payload["user_id"],
                session_id=payload["user_id"],
                input=payload["message"],
                channel=self.type,
            )
            return {"content": result.content}


app = build_app("semente.yaml", channels=[MyChannel()])
```

Enable it by name in the manifest:

```yaml
channels: [streamlit, my-channel]
```

`DomainSpec.channels` can narrow the set further. An empty list means "no
restriction"; when both lists are non-empty, a channel must be enabled in
both. A registered but disabled channel is inert.

Built-in channels are imported automatically when the manifest names them
without an instance: today `whatsapp`. Custom channels still need
`build_app(channels=[...])`. See [Interfaces](interfaces.md) for the
agent-facing counterpart.

## Minimal example

`examples/minimal-chat/app/channels.py` implements `SimpleChannel`:

- `POST /simple/run` — `{user_id, message, session_id?}` runs one harness turn.
- `GET /simple/session/{user_id}` — returns the persisted session state.

```bash
cd examples/minimal-chat
python main.py
curl -X POST localhost:3000/simple/run \
  -H 'Content-Type: application/json' \
  -d '{"user_id":"u1","message":"hello"}'
curl localhost:3000/simple/session/u1
```
