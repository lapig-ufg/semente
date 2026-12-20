# Interfaces

Uma **interface** é um contrato de entrada que expõe o app a outros agentes ou
programas — a contraparte voltada a agentes de um [canal](channels.md). Ela é
montada no app ASGI, mas fala um protocolo de agente, não um transporte humano.

A2A (Agent Card + JSON-RPC) é a interface embutida. O wrapper MCP em
`semente mcp` é uma **ponte de ferramenta de saída**, não uma interface de
entrada, e não é passado para `build_app`.

## Contrato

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

`mount` recebe a harness já construída e o manifesto, exatamente como um canal.
Os handlers precisam chamar `await harness.arun(...)` (o mesmo pipeline de
qualquer outra superfície).

## Registrar e habilitar

```python
from semente.build import build_app

app = build_app("semente.yaml", interfaces=[MyInterface()])
```

```yaml
interfaces: [my-interface]
```

O manifesto e `DomainSpec.interfaces` apenas habilitam/desabilitam nomes
registrados. Uma lista vazia significa "sem restrição"; quando as duas listas
não estão vazias, a interface precisa estar nas duas.

Interfaces embutidas são importadas automaticamente quando o manifesto as
nomeia sem instância: hoje, `a2a`. Interfaces próprias ainda precisam de
`build_app(interfaces=[...])`.

## A2A embutida

```python
from semente.interfaces.agents.a2a import A2A

app = build_app("semente.yaml", interfaces=[A2A()])
```

`A2A()` conecta a harness e o nome do manifesto no momento do mount; o Agent
Card usa o bloco `a2a` do manifesto como fallback quando `card=` não é passado.

Manifestos antigos que listam `a2a` em `channels` são migrados
automaticamente (com aviso). Manifestos novos devem usar `interfaces: [a2a]`.

## API base

Todo app também monta uma API HTTP sempre ativa em `/v1` (`HarnessAPI` em
`interfaces/harness/`). Ela não é alternada por esta lista: health, runs e
session-state existem em toda instância. Veja [API Base](api.md).
