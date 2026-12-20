# API Base

Todo app Semente expõe uma API HTTP sempre ativa em **`/v1`**. Ela é montada
pelo `build_app` antes dos seus canais e interfaces; `/v1` é um prefixo
reservado. O schema OpenAPI fica em `/openapi.json` e a documentação
interativa em `/docs`.

A API base não faz parte dos toggles `channels:`/`interfaces:` do manifesto.

## Autenticação

Defina `SEMENTE_API_KEY` para exigir um Bearer token em `/v1/runs` e
`/v1/users/{user_id}/session_state`:

```bash
export SEMENTE_API_KEY="troque-me"
```

```http
Authorization: Bearer troque-me
```

`GET /v1/health` é sempre público. Se a variável não estiver definida, o
Semente registra um aviso e essas rotas ficam abertas (pensado para
desenvolvimento local).

## `GET /v1/health`

Probe de liveness; sem autenticação.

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

Executa um turno da harness (a resposta HTTP aguarda a conclusão). Retorna
`201 Created` quando o turno termina.

```json
{
  "user_id": "u1",
  "session_id": "s1",
  "message": "olá",
  "images": [{"data": "<base64>", "mime_type": "image/png"}],
  "videos": [],
  "audio": [],
  "files": [{"data": "<base64>", "mime_type": "application/pdf", "name": "doc.pdf"}]
}
```

- `user_id` é obrigatório; `session_id` é opcional e usa `user_id` por padrão.
- `message` pode ficar vazio apenas quando há ao menos uma mídia.
- Mídia é **somente base64** (sem busca por URL). Uma data URL é aceita.
- O turno usa `channel="api"`, então os logs o distinguem de
  WhatsApp/Streamlit.

```bash
curl -X POST http://localhost:3000/v1/runs \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $SEMENTE_API_KEY" \
  -d '{"user_id":"u1","message":"olá"}'
```

```json
{
  "id": "4f5c9f2e8b4a4f1c9c4e2a7d6b3f1a0e",
  "status": "completed",
  "user_id": "u1",
  "session_id": "u1",
  "created_at": "2026-12-20T14:00:00Z",
  "output": {
    "content": "olá de volta",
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

`id` é o mesmo run id usado nos logs do servidor. Mídias de saída usam `data`
em base64 quando há bytes, ou `url` quando o item só carrega uma URL; áudio
inclui `transcript` e arquivos incluem `name`.

Os gates do manifesto/DomainSpec também valem nesta rota — por exemplo, o gate
customizado `max-length` do minimal-chat recusa uma `message` longa sem chamar
o agente.

## `GET /v1/users/{user_id}/session_state`

Lê o estado de sessão persistido. `session_id` é opcional e usa o id do usuário
por padrão.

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

Retorna `200` com `state` vazio quando ainda não há nada persistido.

## Erros

`/v1` usa um único envelope de erro; as outras rotas mantêm o formato padrão
do FastAPI.

```json
{
  "error": {
    "code": "validation_error",
    "message": "Request validation failed.",
    "details": []
  }
}
```

| Status | Código | Quando |
|---|---|---|
| 401 | `unauthorized` | Bearer token ausente/inválido (quando configurado) |
| 404 | `not_found` | Rota `/v1` desconhecida |
| 405 | `method_not_allowed` | Método HTTP errado |
| 422 | `validation_error` | Validação Pydantic ou de base64 |
| 500 | `internal_error` | Falha no turno ou na leitura do estado; detalhes internos não vazam |
