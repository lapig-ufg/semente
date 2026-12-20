# Base API

Every Semente app exposes an always-on HTTP API under **`/v1`**. It is mounted
by `build_app` before your channels and interfaces; `/v1` is a reserved prefix.
The OpenAPI schema is available at `/openapi.json` and the interactive docs at
`/docs`.

The base API is not part of the manifest's `channels:`/`interfaces:` toggles.

## Authentication

Set `SEMENTE_API_KEY` to require a Bearer token on `/v1/runs` and
`/v1/users/{user_id}/session_state`:

```bash
export SEMENTE_API_KEY="change-me"
```

```http
Authorization: Bearer change-me
```

`GET /v1/health` is always public. If the variable is not set, Semente logs a
warning and those routes stay open (intended for local development).

## `GET /v1/health`

Liveness probe; no auth.

```bash
curl http://localhost:3000/v1/health
```

```json
{
  "status": "ok",
  "name": "minimal-chat",
  "version": "0.0.1",
  "api_version": "v1"
}
```

## `POST /v1/runs`

Run one harness turn (the HTTP response waits for completion). Returns
`201 Created` when the run completes.

```json
{
  "user_id": "u1",
  "session_id": "s1",
  "message": "hello",
  "images": [{"data": "<base64>", "mime_type": "image/png"}],
  "videos": [],
  "audio": [],
  "files": [{"data": "<base64>", "mime_type": "application/pdf", "name": "doc.pdf"}]
}
```

- `user_id` is required; `session_id` is optional and defaults to `user_id`.
- `message` may be empty only when at least one media item is present.
- Media is **base64 only** (no URL fetching). A `data:` URL is accepted.
- The run uses `channel="api"`, so logs distinguish it from
  WhatsApp/Streamlit turns.

```bash
curl -X POST http://localhost:3000/v1/runs \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $SEMENTE_API_KEY" \
  -d '{"user_id":"u1","message":"hello"}'
```

```json
{
  "id": "4f5c9f2e8b4a4f1c9c4e2a7d6b3f1a0e",
  "status": "completed",
  "user_id": "u1",
  "session_id": "u1",
  "created_at": "2026-12-20T14:00:00Z",
  "output": {
    "content": "hello back",
    "images": [],
    "videos": [],
    "audio": [],
    "files": [],
    "metrics": {},
    "success": true,
    "stop": false
  }
}
```

`id` is the same run id used in the server logs. Output media uses base64
`data` when bytes are available, or `url` when the item only carries a URL;
audio includes `transcript`, files include `name`.

The manifest/DomainSpec gates apply to this route too — e.g. minimal-chat's
custom `max-length` gate refuses an over-long `message` without calling the
agent.

## `GET /v1/users/{user_id}/session_state`

Read the persisted session state. `session_id` is optional and defaults to the
user id.

```bash
curl "http://localhost:3000/v1/users/u1/session_state" \
  -H "Authorization: Bearer $SEMENTE_API_KEY"
```

```json
{
  "user_id": "u1",
  "session_id": "u1",
  "state": {}
}
```

Returns `200` with an empty `state` when nothing has been persisted yet.

## Errors

`/v1` uses one error envelope; other routes keep FastAPI's default shape.

```json
{
  "error": {
    "code": "validation_error",
    "message": "Request validation failed.",
    "details": []
  }
}
```

| Status | Code | When |
|---|---|---|
| 401 | `unauthorized` | Missing/invalid Bearer token (when configured) |
| 404 | `not_found` | Unknown `/v1` route |
| 405 | `method_not_allowed` | Wrong HTTP method |
| 422 | `validation_error` | Pydantic or media base64 validation |
| 500 | `internal_error` | The harness run or state read failed; internals are not leaked |
