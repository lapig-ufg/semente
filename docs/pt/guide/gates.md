# Gates

Um **gate** é a governança do app dentro da harness. Ele pode inspecionar um
turno, reescrever seu texto ou bloqueá-lo — antes do agente rodar (`INPUT`) ou
antes da resposta ser entregue (`OUTPUT`).

Gates são registrados em código e habilitados por nome; o manifesto nunca os
define.

## Contrato

```python
from semente.gates import Gate, GateContext, GatePhase, GateResult


class NoShoutingGate(Gate):
    name = "no-shouting"
    phases = (GatePhase.INPUT,)

    def evaluate(self, context: GateContext) -> GateResult:
        if context.text.isupper() and len(context.text) > 10:
            return GateResult(
                text=context.text,
                blocked=True,
                response="Evite mensagens em CAIXA ALTA.",
            )
        return GateResult(text=context.text)
```

`GateContext` carrega `phase`, `text`, `session_state`, `user_id`, `channel` e
um dicionário livre `metadata`. `GateResult` carrega o `text` (possivelmente
reescrito), `blocked` e a `response` exibida ao usuário quando bloqueado.

## Registrar e habilitar

```python
from semente.build import build_app

app = build_app("semente.yaml", gates=[NoShoutingGate()])
```

```yaml
gates: [no-shouting]
```

O manifesto e `DomainSpec.gates` apenas habilitam/desabilitam nomes
registrados. Uma lista vazia significa "sem restrição"; quando as duas listas
não estão vazias, o gate precisa estar nas duas. Gates registrados mas
desabilitados ficam inertes.

## Gate embutido

`max-length` acompanha o Semente e pode ser habilitado só pelo manifesto — sem
instância:

```yaml
gates: [max-length]
```

Ele é importado automaticamente (`semente.gates.budget.MaxLengthGate`). Passe
uma instância apenas para usar outro limite ou resposta:

```python
from semente.gates.budget import MaxLengthGate

app = build_app("semente.yaml", gates=[MaxLengthGate(max_chars=500)])
```

Gates próprios ainda precisam ser passados em código.

## Fases

| Fase | Quando | Ao bloquear | Ao reescrever |
|---|---|---|---|
| `INPUT` | após o pré-processamento, antes de guardrails/onboarding | o agente não roda; `response` é a resposta | o texto reescrito segue para os guardrails e o agente |
| `OUTPUT` | após a resposta ser montada e sintetizada, antes da persistência | a resposta é substituída e a mídia é limpa | o conteúdo é substituído; o áudio gerado é limpo (sem ressíntese ainda) |

Gates rodam na ordem da lista; o primeiro bloqueio encerra a cadeia.

## Gates vs. guardrails

- **Guardrails** (`DomainSpec.guardrails`) são a política de privacidade de
  entrada embutida: redação/bloqueio de PII, compartilhada pelo pipeline, portas
  dos canais, texto derivado de mídia e persistência.
- **Gates** são a costura geral de governança: limites de tamanho, políticas e
  (depois) aprovações de permissão/ferramenta.

Eles se compõem: gates de `INPUT` rodam primeiro, depois a cadeia de guardrails.

## Exemplo

`examples/minimal-chat` habilita o gate embutido `max-length` pelo
`semente.yaml` e o executa pelo canal de exemplo: `POST /simple/run` com uma
mensagem longa devolve a recusa sem chamar o agente.
