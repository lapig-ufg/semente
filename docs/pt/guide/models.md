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

Isso vale também para `models.fallback` e para um fallback definido só pelo ambiente
(`FALLBACK_MODEL_PROVIDER=ollama`): no `bare` ou no `adk` ele antes montava um fallback que chamava o Gemini
em silêncio, e agora falha na inicialização (a mensagem diz que o valor veio do ambiente). **Nota de mudança:**
um app bare/ADK existente com `FALLBACK_MODEL_PROVIDER=ollama` deve remover a variável ou usar um provedor que
suporte a engine.

Sem bloco `models` e sem fallback não-Google no ambiente, o comportamento não muda: o modelo vem das variáveis
`PRIMARY_MODEL_*` no agno e do padrão da engine no bare e no ADK.

### Escrevendo um provedor customizado

Herde de `ModelProvider`, defina `name` e implemente o gancho de cada engine
desejada. Este exemplo é um provedor para a engine `bare` (não precisa de
biblioteca de fornecedor e roda offline). Salve como `domain/upper.py` no seu app:

```python
# domain/upper.py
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
from semente.domain import DomainSpec
from semente.models import register_provider

from .upper import UpperProvider

register_provider(UpperProvider)
domain_spec = DomainSpec(name="shout")
```

O app precisa desse `domain/__init__.py` (o `domain_module` do manifesto, padrão `domain`) expondo um
`domain_spec`, mesmo que ele não declare mais nada.

O registro é **global ao processo**: `build_app(providers=[...])` e `register_provider(...)` escrevem nele,
então um provedor com o mesmo `name` substitui o anterior (é também assim que se substitui um nativo) e
continua registrado para todo app criado depois no mesmo processo (testes devem chamar `unregister_provider`).

Registrar um provedor com o nome de um nativo (`google`, `ollama`) o substitui.
Um nome desconhecido falha na inicialização:

```text
ValueError: models.primary: unknown model provider 'upper' (available: google, ollama); register it with build_app(providers=[...]) or semente.models.register_provider(...)
```

`semente provider primary <nome>` também aceita nomes customizados (com um
aviso, pois só escreve o manifesto). `semente provider key` só funciona para os
nativos, porque só deles se conhecem os nomes das chaves.

## Roteamento: modelo leve e modelo pesado

Por padrão um único modelo responde todos os turnos. Com roteamento, um
**avaliador** olha cada turno e escolhe o modelo: um leve, rápido e barato para
mensagens simples, e um maior (com thinking) para pedidos complexos. Isso
economiza tokens sem prejudicar os casos difíceis.

```yaml
models:
  primary: { provider: google, id: gemini-3.5-flash-lite }      # a rota leve/padrão
  fallback: { provider: ollama, id: gemma4:31b-cloud }          # opcional, inalterado
  routes:                                                       # roteamento LIGADO quando não vazio
    heavy: { provider: google, id: gemini-3.5-pro, thinking: high }
  router:                                                       # opcional
    evaluator: heuristic        # nome de um avaliador registrado (padrão: heuristic)
    options: { min_chars: 500 } # argumentos nomeados do avaliador
```

- `primary` é a **rota padrão**. `routes.<nome>` adiciona modelos nomeados; a
  rota pesada convencional é `heavy`. Nomes são minúsculos (`[a-z][a-z0-9_]*`)
  e não podem ser `primary` nem `fallback`. Cada rota exige `provider` e `id`.
- O avaliador devolve o **nome** de uma rota, então é possível ter mais de dois
  modelos.
- Sem `models.routes`, nada muda: nenhum roteador é criado.
- **O fallback compõe por rota**: quando existe `models.fallback`, cada rota é
  envolvida por ele, então um modelo pesado que falha tenta de novo no fallback.
- **Escopo**: só o agente principal é roteado. O agente de boas-vindas e os
  subagentes (resumo, persona, feedback, mídia) mantêm seus próprios modelos.
- Se o avaliador lançar exceção ou devolver uma rota não declarada, o turno vai
  para `primary` e um aviso é registrado. Um problema de roteamento nunca
  derruba um turno.
- A rota escolhida entra nas métricas do turno (`turn.metrics["route"]` e
  `turn.metrics["route_model"]`) e é registrada em INFO, para você ajustar.
- Erros de configuração falham na inicialização: um avaliador que precisa de uma
  rota não declarada, um nome de avaliador desconhecido ou `router.options`
  inválido.

Um exemplo completo e offline (provedor customizado mais avaliador customizado,
sem rede) está em `examples/model-routing`:

```bash
cd examples/model-routing && python demo.py
```

O `demo.py` não precisa de chave de API. Servir o exemplo com `main.py` (`build_app`) também constrói o
agente de boas-vindas e os subagentes, que usam o modelo Gemini padrão, então exige `GOOGLE_API_KEY` para
iniciar; qualquer valor serve para construir, e só um turno que chegue a esses agentes chamaria o Gemini.

### O avaliador padrão

`heuristic` é determinístico, offline e gratuito: sem chamada de LLM, sem
latência. Um turno vai para `heavy` quando qualquer condição abaixo é verdadeira;
caso contrário vai para `primary`:

- o texto tem pelo menos `min_chars` caracteres (padrão `500`);
- o texto contém uma palavra-chave pesada (inglês e português: "analyze",
  "compare", "step by step", "calcule", "passo a passo", ...). A comparação
  ignora maiúsculas e acentos e é um teste de substring;
- o turno tem arquivos anexados (`heavy_on_files`, padrão ligado);
- o turno carrega um payload geoespacial (`heavy_on_geo`, padrão ligado).

| Opção | Padrão | Significado |
|---|---|---|
| `route` | `heavy` | Nome da rota devolvida para turnos complexos |
| `min_chars` | `500` | Limite de tamanho (int > 0) |
| `keywords` | lista nativa | Substitui a lista de palavras-chave (`[]` desliga a regra) |
| `extra_keywords` | `[]` | Acrescenta à lista de palavras-chave |
| `heavy_on_files` | `true` | Arquivos escalam |
| `heavy_on_geo` | `true` | Entrada geoespacial escala |

O avaliador `fixed` sempre devolve uma rota (`options: { route: heavy }`); use
para testar o modelo pesado ou fazer um A/B.

### Avaliador customizado

Herde de `ComplexityEvaluator`, devolva o nome de uma rota e registre com
`@complexity_evaluator` no pacote do seu domínio (ele é importado antes da
construção dos agentes):

```python
from semente.models import ComplexityEvaluator, RoutingContext, complexity_evaluator


@complexity_evaluator("by_user")
class ByUser(ComplexityEvaluator):
    routes = ("heavy",)  # rotas que pode devolver além de "primary"; conferidas na inicialização

    def __init__(self, vip_users=()):
        if isinstance(vip_users, str) or not all(isinstance(u, str) for u in vip_users):
            raise ValueError("vip_users must be a list of strings")  # uma string viraria um conjunto de letras
        self.vip_users = set(vip_users)

    def evaluate(self, ctx: RoutingContext) -> str:
        return "heavy" if ctx.user_id in self.vip_users else "primary"
```

```yaml
models:
  routes:
    heavy: { provider: google, id: gemini-3.5-pro }
  router:
    evaluator: by_user
    options: { vip_users: [ana, bruno] }
```

O harness chama `evaluate` no caminho síncrono (`run`) e `aevaluate` no assíncrono (`arun`), que é o que os
canais usam. Um avaliador que sobrescreve só um deles roteia os dois caminhos de forma diferente. Implemente
`evaluate` e deixe `aevaluate` herdar, ou implemente os dois com a mesma regra (o exemplo com LLM abaixo faz isso).

Valide suas opções no `__init__`: elas vêm direto do YAML, então `vip_users: ana` (uma string, não uma lista)
viraria em silêncio um conjunto de letras. Um `ValueError` levantado ali é reportado com o prefixo
`models.router.options`.

`RoutingContext` é somente leitura: `text`, `images`, `audio`, `files`
(contagens), `has_geo`, `session_state`, `user_id` e `input` (o `AgentInput`
completo). Sobrescreva `aevaluate` para trabalho assíncrono; o padrão chama
`evaluate`.

### Avaliador baseado em LLM (extensão)

Um LLM pode julgar a complexidade melhor que regras, ao preço de uma chamada
extra em todo turno (custo e latência, o que anula parte do objetivo). O Semente
não inclui um; este é um ponto de partida. Um juiz pode falhar de duas formas: a chamada lança exceção, ou
devolve algo que não é uma rota (por exemplo um payload de erro como texto da resposta). O exemplo trata as
duas do mesmo jeito e usa a heurística sempre que a resposta não for exatamente `heavy` ou `primary`:

```python
from semente.async_utils import arun_agent
from semente.backends.base import AgentInput, AgentSpec, ModelSpec
from semente.backends.registry import get_backend
from semente.models import ComplexityEvaluator, HeuristicEvaluator, complexity_evaluator

JUDGE = "Reply with exactly one word: heavy if the request needs deep reasoning, else primary."


@complexity_evaluator("llm")
class LlmEvaluator(ComplexityEvaluator):
    routes = ("heavy",)

    def __init__(self, provider="google", id="gemini-3.5-flash-lite"):
        spec = AgentSpec(name="router", instructions=lambda ctx: JUDGE,
                         model=ModelSpec(provider, id))
        self._judge = get_backend().build_agent(spec)
        self._heuristic = HeuristicEvaluator()

    @staticmethod
    def _parse(text: str) -> str | None:
        """The judge's route, or None when the answer is anything but exactly one of the two words
        (an error payload, an empty reply, free text)."""
        answer = (text or "").strip().lower().strip(".")
        return answer if answer in ("heavy", "primary") else None

    def evaluate(self, ctx):
        try:
            route = self._parse(self._judge.run(AgentInput(text=ctx.text)).content)
        except Exception:
            route = None
        return route or self._heuristic.evaluate(ctx)

    async def aevaluate(self, ctx):
        try:
            route = self._parse((await arun_agent(self._judge, AgentInput(text=ctx.text))).content)
        except Exception:
            route = None
        return route or self._heuristic.evaluate(ctx)
```

## Thinking

`thinking` é definido por modelo (`primary`, `fallback` ou qualquer rota).
Omitido, o modelo não é tocado, que é o comportamento de hoje.

| Valor | Significado |
|---|---|
| `off` | Desliga o thinking (Gemini: orçamento 0; Ollama: `think=false`) |
| `minimal`, `low`, `medium`, `high` | Nível de thinking (Gemini 3.x: `thinking_level`; Ollama: `think=true`) |
| um inteiro `>= 0` | Orçamento de tokens (Gemini 2.5: `thinking_budget`; Ollama: `0` desliga, senão liga) |

`true`/`false` e números negativos são rejeitados quando o manifesto carrega.

| Engine | Provedor | Aplicado como |
|---|---|---|
| agno | `google` | `thinking_level` ou `thinking_budget` no modelo Gemini |
| agno | `ollama` | `request_params={"think": ...}` |
| bare | `google` | `ThinkingConfig` em toda requisição (sync e async) |
| adk | qualquer | **Não aplicado**; um aviso é registrado na inicialização |

O `thinking` só é aplicado pelo provedor nativo `google` (agno e bare) e pelo `ollama` (agno); o ADK o
ignora. Um provedor customizado o recebe em `spec.thinking` e decide o que fazer com ele.

Casar o valor com a geração do modelo é responsabilidade sua: o Gemini 2.5 usa
orçamento, o Gemini 3.x usa nível. Se a API rejeitar, o erro passa pelo
fallback quando há um configurado.
