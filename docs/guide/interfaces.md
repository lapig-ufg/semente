# Interfaces

An **interface** is an inbound contract that exposes the app to other agents or
programs — the agent-facing counterpart of a [channel](channels.md). It is
mounted on the ASGI app, but it speaks an agent protocol rather than a human
transport.

A2A (Agent Card + JSON-RPC) is the built-in interface. The MCP wrapper in
`semente mcp` is an **outbound tool bridge**, not an inbound interface, and is
not passed to `build_app`.

## Contract

```python
from semente.interfaces import Interface


class MyInterface(Interface):
    type = "my-interface"

    def mount(self, app, *, harness, manifest):
        @app.post("/my-interface")
        async def receive(payload: dict):
            result = await harness.arun(
                user_id=payload["user_id"],
                session_id=payload["user_id"],
                input=payload["message"],
                channel=self.type,
            )
            return {"content": result.content}
```

`mount` receives the already-built harness and the manifest, exactly like a
channel. Request handlers must call `await harness.arun(...)` (the same pipeline
as every other surface).

## Register and enable

```python
from semente.build import build_app

app = build_app("semente.yaml", interfaces=[MyInterface()])
```

```yaml
interfaces: [my-interface]
```

The manifest and `DomainSpec.interfaces` only enable/disable registered names.
An empty list means "no restriction"; when both lists are non-empty, an
interface must be listed in both.

Built-in interfaces are imported automatically when the manifest names them
without an instance: today `a2a`. Custom interfaces still need
`build_app(interfaces=[...])`.

## Built-in A2A

```python
from semente.interfaces.agents.a2a import A2A

app = build_app("semente.yaml", interfaces=[A2A()])
```

`A2A()` binds the harness and the manifest name at mount time; the Agent Card
falls back to the manifest `a2a` block when no `card=` is passed.

Legacy manifests that list `a2a` under `channels` are migrated automatically
(with a warning). New manifests should use `interfaces: [a2a]`.

## Base API

Every app also mounts an always-on HTTP API at `/v1` (`HarnessAPI` under
`interfaces/harness/`). It is not toggled by this list: health, runs and
session-state are available in every instance. See [Base API](api.md).
