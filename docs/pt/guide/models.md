# Modelos

Qual modelo responde a um turno é configurado no bloco `models` do manifesto
(veja [Manifesto](/pt/guide/manifest#resolucao-de-modelos)). Esta página explica
como o Semente transforma o nome de um `provider` em um objeto de modelo e como
plugar o seu próprio.

## Provedores

Um **provedor** é o objeto que sabe construir um modelo para cada engine. Todo
valor de `models.*.provider` no `semente.yaml` nomeia um provedor registrado.
Não há `if/else` sobre nomes de provedor no código de construção: as engines
consultam o registro.

```python
from semente.models import ModelProvider

class ModelProvider:
    name: str = ""                    # o valor usado no manifesto
    env_keys: tuple[str, ...] = ()    # informativo: variáveis de ambiente que o provedor lê

    def for_agno(self, spec): ...     # devolve um Model do agno
    def for_bare(self, spec): ...     # devolve um Provider do bare (a porta)
    def for_adk(self, spec): ...      # devolve um modelo do ADK (string ou BaseLlm)
```

`spec` é um `ModelSpec` com `provider` e `model_id`. Um provedor implementa
**apenas as engines que suporta**; as demais lançam
`UnsupportedEngineError("model provider 'x' does not support engine 'bare'")`.

### Provedores nativos

| Provedor | agno | bare | adk |
|---|---|---|---|
| `google` | sim | sim | sim |
| `ollama` | sim | não | não |

`ollama` no `bare` ou no `adk` antes caía no Gemini (bare) ou tinha o provedor
ignorado (ADK). Agora falha na inicialização com uma mensagem que nomeia a
chave do manifesto, por exemplo `models.primary: model provider 'ollama' does not support engine 'bare'`.

Sem bloco `models`, o comportamento não muda: o modelo vem das variáveis
`PRIMARY_MODEL_*` no agno e do padrão da engine no bare e no ADK.

### Escrevendo um provedor customizado

Herde de `ModelProvider`, defina `name` e implemente o gancho de cada engine
desejada. Este exemplo é um provedor para a engine `bare` (não precisa de
biblioteca de fornecedor e roda offline):

```python
from semente.backends.bare.providers import GenerateResult, Provider
from semente.models import ModelProvider


class _UpperProvider(Provider):
    """Um Provider do bare: uma ida e volta tipada, texto entra, texto sai."""

    name = "upper"

    def __init__(self, model_id: str):
        self.default_model = model_id

    def generate(self, system, message=None, model_id=None, tools=None,
                 history=None, media=None):
        user = history[-1]["content"] if history else (message or "")
        return GenerateResult(text=f"[{model_id or self.default_model}] {user.upper()}")


class UpperProvider(ModelProvider):
    name = "upper"

    def for_bare(self, spec):
        return _UpperProvider(spec.model_id)
```

Depois use no manifesto:

```yaml
engine: bare
models:
  primary: { provider: upper, id: shout-1 }
```

### Registrando provedores

Passe uma lista ao montar o app. Instâncias e classes são aceitas (a classe é
instanciada sem argumentos):

```python
from semente.build import build_app

app = build_app("semente.yaml", providers=[UpperProvider()])
```

Apps iniciados por `semente launch streamlit` chamam `get_harness()` sem
argumentos; registre então a partir do pacote de domínio, que é importado antes
da construção dos agentes:

```python
# domain/__init__.py
from semente.models import register_provider

register_provider(UpperProvider)
```

Registrar um provedor com o nome de um nativo (`google`, `ollama`) o substitui.
Um nome desconhecido falha na inicialização:

```text
ValueError: models.primary: unknown model provider 'upper' (available: google, ollama); register it with build_app(providers=[...]) or semente.models.register_provider(...)
```

`semente provider primary <nome>` também aceita nomes customizados (com um
aviso, pois só escreve o manifesto). `semente provider key` só funciona para os
nativos, porque só deles se conhecem os nomes das chaves.
