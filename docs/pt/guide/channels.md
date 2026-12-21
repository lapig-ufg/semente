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

### Pinos de localização

Quando o usuário envia um pino de localização, o canal o transforma em uma mensagem para o agente.
Por padrão é o texto fixo `I want to register my property at coordinates Lat: <lat> Long: <lon>.`

Para que o pino cadastre uma feição do tipo que você escolher, por meio de um `FeatureSource`
que você escolher (veja [Feições](/pt/guide/features) e [Fontes de Propriedade](/pt/guide/property-sources)),
configure no manifesto:

```yaml
feature_types:
  farm:
    description: Uma propriedade rural cadastrada pelo usuário
    attributes:
      owner_name: {type: str, required: true}
whatsapp:
  location_pin:
    source: plots        # chave de um FeatureSource registrado (@feature_source, geo_files, buffer, ...)
    feature_type: farm   # opcional quando há exatamente um tipo de feição declarado
```

ou por parâmetros, que vencem o manifesto:

```python
from semente.build import build_app
from semente.channels.messaging.whatsapp import Whatsapp

app = build_app(
    "semente.yaml",
    channels=[Whatsapp(location_source="plots", location_feature_type="farm")],
)
```

O que acontece com um pino:

1. O pino vira uma mensagem que instrui o agente a chamar `create_feature` com esse
   `feature_type`, as coordenadas e `source="plots"`. O agente passa por todo o pipeline do
   harness (aceite dos termos, gates de onboarding, guardrails, histórico); o canal não cria
   feições por conta própria.
2. `create_feature` com `source` consulta **somente essa fonte** pelo polígono no ponto.
   A fonte do pino é permitida mesmo fora de `property_sources`; para qualquer outra fonte a ferramenta
   só aceita as que estão habilitadas lá.

Validado na inicialização (`build_app` lança um `ValueError` com o motivo caso contrário):

- a fonte precisa estar registrada (a mensagem lista as chaves registradas);
- `feature_types` precisa estar declarado no `semente.yaml`;
- `feature_type` precisa estar declarado, ou omitido quando existe exatamente um tipo.

Uma fonte registrada mas fora de `property_sources` só gera um aviso no log. Sem
`whatsapp.location_pin` e sem parâmetros, nada muda.

O `source` do pino é uma instrução ao modelo mais uma restrição da busca no servidor; não é uma barreira de
segurança além da allowlist de fontes da ferramenta `create_feature` (fontes habilitadas mais a do pino). As
coordenadas são validadas antes de chegar ao agente: precisam ser números finitos dentro de +-90/+-180; caso
contrário o pino é descartado com um aviso e o usuário recebe "Sorry, I could not read that location." (o texto fixo do canal, em inglês como as demais respostas dele).

**Testando um pino sem WhatsApp.** O texto que o agente recebe é montado por funções simples, então você
confere sua configuração e seus textos localizados sem webhook, Valkey ou conta Meta:

```python
import importlib
import sys

sys.path.insert(0, ".")  # execute na pasta do app (a que tem o semente.yaml)

from semente.channels.messaging.whatsapp.helpers import extract_message_content
from semente.channels.messaging.whatsapp.location import resolve_location_pin, validate_location_texts
from semente.configs.prompts import set_prompts_dir
from semente.features import configure
from semente.manifest import Manifest

manifest = Manifest.load("semente.yaml")
importlib.import_module(manifest.domain_module)  # registra as suas FeatureSources
configure(manifest)  # registra as fontes de geo_files, como `plots`
prompts = manifest.prompts_dir or (f"prompts/{manifest.language}" if manifest.language != "en" else None)
if prompts:
    set_prompts_dir(prompts)  # usa os textos do idioma do app, como o harness faz

validate_location_texts()  # os templates do hooks.yml só usam placeholders válidos
pin_cfg = manifest.whatsapp["location_pin"]
pin = resolve_location_pin(pin_cfg["source"], pin_cfg.get("feature_type"), manifest)

message = {"type": "location", "location": {"latitude": -16.6, "longitude": -49.2}}
print(extract_message_content(message, pin).text)
```

A receita carrega antes o domínio e os geo files do manifesto (uma fonte de `geo_files` como `plots` só existe
depois de `configure(manifest)`) e seleciona os textos do idioma do app, então um app `language: pt` imprime o
texto localizado.

Passar `Whatsapp(location_source=...)` para `build_app(channels=[...])` só tem efeito quando `whatsapp`
também está em `channels:` no `semente.yaml`; caso contrário o canal fica inerte e o `build_app` registra um aviso.

Para exercitar o webhook real localmente (`curl` em `/whatsapp/webhook`), defina
`WHATSAPP_SKIP_SIGNATURE_VALIDATION=true`; isso desliga a checagem de assinatura, então use só na sua máquina.
O webhook também precisa de Valkey/Redis para o debounce.

Placeholders disponíveis nos textos do pino: `location_pin_default` aceita `{latitude}` e `{longitude}`;
`location_pin_feature` aceita `{latitude}`, `{longitude}`, `{feature_type}`, `{feature_description}` e
`{source}`. Especificações de formato são permitidas (`{latitude:.4f}`, `{longitude:>10}`) e `{{`/`}}` escapam
chaves. Qualquer outra coisa (nome desconhecido, `{}`, `{0}` ou acesso a atributo como `{latitude.x}`) faz a
inicialização falhar com a lista dos válidos.

Os textos ficam no grupo `whatsapp` do [`hooks.yml`](/pt/guide/prompts#hooks-yml), então podem ser
localizados. Por exemplo, em `prompts/pt/hooks.yml`:

```yaml
whatsapp:
  location_pin_default: "Quero cadastrar minha propriedade nas coordenadas Lat: {latitude} Long: {longitude}."
  location_pin_feature: |
    Enviei um pino de localização em Lat: {latitude} Long: {longitude}. Cadastre como "{feature_type}"
    ({feature_description}): chame create_feature com feature_type="{feature_type}",
    latitude={latitude}, longitude={longitude} e source="{source}".
```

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
