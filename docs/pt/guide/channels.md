# Canais

O Semente traz dois canais — **WhatsApp** (produção, para usuários finais) e
**Streamlit** (desenvolvimento, para depuração) — e uma **interface de agente
A2A** (agente-para-agente). Canais e interface executam o mesmo Harness; o
código vive em `semente/channels/` e `semente/interfaces/`, respectivamente.

## Streamlit

A interface Streamlit é um chat com um painel de depuração (estado da sessão,
roteamento de agentes, chamadas de ferramentas, métricas).

```bash
export SEMENTE_MANIFEST=semente.yaml
semente launch streamlit
```

Ou execute o script diretamente:

```bash
streamlit run "$(python -c 'import semente, pathlib; print(pathlib.Path(semente.__file__).parent / "channels/ui/streamlit/streamlit_webapp.py")')"
```

## WhatsApp

O canal WhatsApp é um webhook FastAPI para a
[WhatsApp Business API](https://developers.facebook.com/docs/whatsapp/cloud-api).
Ele cuida de:

- Verificação de assinatura do webhook
- Download de mídia (imagens, áudio, vídeo)
- **Debouncing** de mensagens (Valkey/Redis) — agrupa mensagens enviadas em rajada
- **Fracionamento** de respostas longas — divide respostas marcadas com `[PAUSA]` em blocos espaçados
- Indicadores de digitação

### Ponto de entrada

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

### Ambiente necessário

| Variável | Descrição |
|---|---|
| `WHATSAPP_ACCESS_TOKEN` | Token de acesso da Cloud API |
| `WHATSAPP_VERIFY_TOKEN` | Token de verificação do webhook |
| `WHATSAPP_PHONE_NUMBER_ID` | ID do número de telefone |
| `WHATSAPP_APP_SECRET` | Segredo do app (validação de assinatura) |
| `VALKEY_HOST` / `VALKEY_PORT` / `VALKEY_DB` | Valkey/Redis para debouncing (produção) |

### Expondo localmente com ngrok

```bash
ngrok config add-authtoken <AUTH>
ngrok http 3000
```

Aponte a URL do webhook do WhatsApp para a URL HTTPS do ngrok.

## A2A

A interface A2A expõe o agente pelo
[protocolo Agent2Agent](https://a2a-protocol.org), para que outros agentes
(de qualquer framework) o descubram e o chamem. Ela passa pelo mesmo Harness
dos canais, então guardrails, sumarização e sessões se aplicam.

Habilite-a no manifesto e execute o ponto de entrada FastAPI:

```yaml
interfaces: [a2a]
```

```bash
python main.py
```

| Endpoint | Finalidade |
|---|---|
| `GET /.well-known/agent-card.json` | Agent Card (descoberta). `/.well-known/agent.json` também funciona |
| `POST /a2a` | Endpoint JSON-RPC 2.0 |

```bash
curl -s http://localhost:3000/a2a -H 'Content-Type: application/json' -d '{
  "jsonrpc": "2.0", "id": 1, "method": "message/send",
  "params": {"message": {
    "kind": "message", "role": "user", "messageId": "m1",
    "parts": [{"kind": "text", "text": "What is the Harness?"}]
  }}
}'
```

A resposta é uma `message` com uma parte de texto e um `contextId`. Envie o
mesmo `contextId` de volta para continuar a conversa (ele corresponde à sessão
do Semente).

**Escopo.** Somente texto. `message/stream` retorna `-32004` (não
suportado); `tasks/get`, `tasks/cancel` e `tasks/resubscribe` retornam
`-32001` (sem tasks — as respostas são mensagens imediatas). Métodos
desconhecidos retornam `-32601`; entrada malformada retorna
`-32700`/`-32600`/`-32602`; uma falha do Harness retorna `-32603` sem
vazar detalhes.

O Agent Card é construído a partir do `name` do manifesto e do
[bloco `a2a`](/pt/guide/manifest#a2a-agent-card) opcional.

| Variável | Finalidade |
|---|---|
| `A2A_API_KEY` | Se definida, `POST /a2a` exige `Authorization: Bearer <chave>` ou `X-API-Key`. O card continua público e anuncia o esquema |
| `A2A_PUBLIC_URL` | URL pública base escrita no card (defina atrás de proxy/ngrok) |

### Use como ferramenta MCP

`semente mcp` encapsula **qualquer** agente A2A como uma única ferramenta
[MCP](https://modelcontextprotocol.io), para que clientes MCP (Claude Desktop,
Cursor, ...) possam fazer perguntas a ele. É um servidor stdio que repassa cada
chamada ao `POST /a2a` do agente; a ferramenta leva o nome do Agent Card
(`ask_<nome>`) e mantém uma conversa por processo do servidor.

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

| Opção | Finalidade |
|---|---|
| `--url` | URL base do agente A2A (obrigatória) |
| `--name` | Nome da ferramenta/agente (padrão: o nome do Agent Card) |
| `--api-key` | Chave Bearer (padrão: `A2A_API_KEY`) |

A ferramenta recebe `message` e um `context_id` opcional para escolher outra
conversa.

## Adicionando um canal

Um canal é um adaptador de borda: monta rotas de transporte no app ASGI e
aguarda `harness.arun(...)`. Implemente o contrato `Channel` e registre a
instância com `build_app`:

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

Habilite-o pelo nome no manifesto:

```yaml
channels: [streamlit, my-channel]
```

`DomainSpec.channels` pode restringir ainda mais o conjunto. Uma lista vazia
significa "sem restrição"; quando as duas listas não estão vazias, o canal
precisa estar nas duas. Um canal registrado mas desabilitado fica inerte.

Canais embutidos são importados automaticamente quando o manifesto os nomeia
sem instância: hoje, `whatsapp`. Canais próprios ainda precisam de
`build_app(channels=[...])`. Veja [Interfaces](interfaces.md) para a
contraparte voltada a agentes.

## Exemplo mínimo

`examples/minimal-chat/app/channels.py` implementa `SimpleChannel`:

- `POST /simple/run` — `{user_id, message, session_id?}` roda um turno da harness.
- `GET /simple/session/{user_id}` — devolve o estado de sessão persistido.

```bash
cd examples/minimal-chat
python main.py
curl -X POST localhost:3000/simple/run \
  -H 'Content-Type: application/json' \
  -d '{"user_id":"u1","message":"hello"}'
curl localhost:3000/simple/session/u1
```
