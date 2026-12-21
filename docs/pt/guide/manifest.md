# Referência do Manifesto

O manifesto (`semente.yaml`) é a configuração em nível de app. Todo campo é
opcional, exceto `name` e `domain_module`.

```yaml
name: my-app                 # nome do app
language: pt-BR              # opcional; carrega prompts/<lang>/ se existir
domain_module: domain        # caminho de import que expõe `domain_spec`
prompts_dir: domain/prompts  # opcional; diretório de prompts explícito (sobrescreve language)
engine: agno                 # agno (padrão) | adk | bare
channels: [streamlit]        # canais habilitados (streamlit, whatsapp, os seus)
interfaces: []               # interfaces voltadas a agentes habilitadas (ex.: a2a)
gates: []                    # gates habilitados, registrados em build_app
features:                    # booleanos valem true por padrão (terms-acceptance: false)
  onboarding: true           # etapa de boas-vindas + nome/função antes do agente principal; false = responde direto
  first-contact: true        # primeira conversa de persona (saudação + nome/função); false = sem saudação/nome-função
  tts: true                  # anexa a ferramenta TTS ao agente de boas-vindas
  interaction-assessment: true  # ciclo de satisfação/persona + captura DPO/SFT, ou {enable: true, window_size: 5}
  summarization: true        # resumo contínuo da conversa
  guardrails: true           # guardrails de entrada plugáveis (DomainSpec.guardrails)
  terms-acceptance:          # portão de termos no onboarding — desligado se não habilitado
    enable: true
    file: domain/terms.md    # texto de referência dos termos (obrigatório se habilitado)
    url: https://example.com/terms  # opcional: link enviado na primeira mensagem
property_sources: [buffer]    # opcional; fontes de propriedade habilitadas, por prioridade
geo_files:                   # opcional; arquivos geoespaciais registrados como fontes globais de feição
  plots: data/plots.geojson  # caminho relativo a este arquivo
feature_types:               # opcional; interfaces de feição (ROI) customizadas, veja Feições
  farm:
    attributes: { owner_name: { type: str, required: true } }
models:                      # sobrescrita opcional da configuração de modelo por variáveis de ambiente
  primary: { provider: google, id: gemini-3.5-flash-lite }
  fallback: { provider: ollama, id: gemma4:31b-cloud }
```

## Campos

| Campo | Tipo | Padrão | Descrição |
|---|---|---|---|
| `name` | `str` | — | Nome do app; formatado nos prompts de onboarding e exibido no `semente status`. |
| `language` | `str` | `en` | Seleciona `prompts/<language>/` quando existe. |
| `domain_module` | `str` | `domain` | Caminho de import do módulo que expõe `domain_spec`. |
| `prompts_dir` | `str` | — | Diretório de prompts explícito (relativo ao cwd). Sobrescreve `language`. |
| `engine` | `str` | `agno` | Engine de agentes: `agno`, `adk` ou `bare`. Veja [Engines](engines.md). |
| `channels` | `list` | `[streamlit]` | Canais habilitados. `streamlit` é a UI launcher; `whatsapp` e nomes próprios são montados pelo `build_app` quando registrados lá. |
| `interfaces` | `list` | `[]` | Interfaces voltadas a agentes habilitadas (`a2a`, nomes próprios). |
| `gates` | `list` | `[]` | Gates habilitados, registrados por `build_app(gates=[...])`. |
| `features` | `dict` | todas `true` (exceto `terms-acceptance`) | Interruptores de features (veja abaixo). |
| `models` | `dict` | — | Sobrescreve a configuração de modelo do `.env`. |
| `property_sources` | `list` (ou uma `str`) | `[buffer]` quando omitido ou vazio | Chaves das [fontes de propriedade](property-sources.md) habilitadas, por prioridade. Uma string única é uma chave; qualquer valor que não seja string ou lista de strings levanta `ValueError`. A variável `SEMENTE_PROPERTY_SOURCES` tem precedência (ignorada se só tiver separadores). |
| `geo_files` | `dict` (nome → caminho) | `{}` | Arquivos geoespaciais registrados como [fontes de feição](features.md#_3-arquivos-geoespaciais-como-fonte-global) globais; os caminhos são relativos ao manifesto; um arquivo ausente ou corrompido interrompe a inicialização. Requer o extra `geo`. |
| `feature_types` | `dict` (nome → definição) | `{}` | Interfaces de [feição](features.md) customizadas (`description`, `attributes` tipados). Validado no carregamento (`ValueError` com o caminho). Quando presente, o harness adiciona as ferramentas de CRUD de feições e descreve os tipos ao agente. |

## Habilitar/desabilitar componentes

`channels`, `interfaces` e `gates` apenas **habilitam ou desabilitam**
componentes registrados em código:

```python
app = build_app(
    "semente.yaml",
    channels=[MyChannel()],
    interfaces=[A2A()],
    gates=[MyGate()],
)
```

- Um componente passado ao `build_app` mas não listado aqui fica registrado,
  porém inerte (logado, não montado/executado).
- Se o nome listado for um componente embutido (`whatsapp`, `a2a`) e nenhuma
  instância for passada, ele é importado automaticamente do registro embutido.
  Componentes próprios ainda precisam de uma instância em código. Ainda não há
  gates embutidos.
- `DomainSpec.channels`, `DomainSpec.interfaces` e `DomainSpec.gates` podem
  restringir ainda mais o conjunto. Quando o manifesto e o domínio listam
  nomes, o componente precisa estar nos **dois**.
- Uma lista vazia significa "sem restrição" naquela camada.

A API HTTP base sempre ativa (`/v1`) é montada pelo `build_app`
independentemente dessas listas; veja [API Base](api.md).

## Resolução da engine

O campo `engine` do manifesto é o primeiro resolvedor. Quando ausente, o Semente
recorre à variável de ambiente `SEMENTE_ENGINE` e depois ao padrão `agno`:

```bash
export SEMENTE_ENGINE=adk    # vale quando o manifesto não tem o campo engine
```

## Interruptores de features

| Interruptor | Quando desligado |
|---|---|
| `onboarding` | Todo o portão de onboarding (termos + nome/função) é ignorado: cada turno vai direto ao agente principal, mesmo para um usuário novo e anônimo. Pensado para bots de propósito único como o [Groot](/pt/showcase/groot). Ligado por padrão. |
| `first-contact` | A saudação e a conversa de persona são puladas: não há turno de primeiro contato e nome/função nunca são pedidos. O aceite dos termos, quando habilitado, continua rodando com sua etapa de termos (cujo prompt saúda o usuário). Com esta e `terms-acceptance` desligadas, o agente de boas-vindas nunca é chamado. Ligado por padrão. |
| `tts` | O agente de boas-vindas é construído sem a ferramenta TTS. |
| `interaction-assessment` | Todo o ciclo — agente de satisfação, persistência e captura DPO/SFT, atualizações de persona e remediação — é omitido da execução. Booleano ou `{enable, window_size}` — veja [Feedback e Fine-Tuning](feedback.md). |
| `summarization` | A etapa de resumo contínuo da conversa é omitida. |
| `guardrails` | A cadeia de guardrails do app (`DomainSpec.guardrails`) é ignorada em todo lugar — veja [Guardrails](guardrails.md). |
| `terms-acceptance` | A etapa de termos é pulada: novos usuários vão direto à etapa de persona (e o portão do BD nunca pede uma linha de aceite). Desligado por padrão. |

Chaves ausentes valem como habilitadas, **exceto `terms-acceptance`, que fica
desligada a menos que habilitada** — um framework neutro quanto ao domínio não
pode presumir que o app tem termos a aceitar. Desligue todo o subsistema com
`interaction-assessment: false` (isso também poupa uma chamada de LLM por turno).

### Aceite dos termos

Quando habilitado, a primeira mensagem do agente de boas-vindas pede ao usuário
que aceite os Termos de Uso, e `accept_terms_and_conditions` registra o aceite na
tabela `user_terms_acceptance`. O `file` é o texto de referência que o agente
pode citar se o usuário fizer perguntas (o texto completo nunca é colado sem ser
solicitado); `url` é opcional e, quando definida, é enviada literalmente nessa
primeira mensagem. Um `file` ausente ou ilegível falha na inicialização — o
consentimento nunca é registrado sem termos que o usuário pudesse ter lido. Os
caminhos são resolvidos relativos ao `semente.yaml`.

O primeiro `semente feature terms-acceptance --enable` (ou
`feature add terms-acceptance`) cria `domain/terms_example.md` e configura o
`file` para você; substitua esse exemplo pelos seus termos reais. Arquivos
existentes e um `file` já configurado nunca são sobrescritos.

### Primeiro contato

`first-contact` controla a etapa de primeiro contato que normalmente vem depois
dos termos: o agente de boas-vindas saúda o usuário e pergunta o nome e a função
uma vez. Com ela desligada, não existe turno de primeiro contato e nome/função
nunca são pedidos; o agente principal conduz a conversa. O aceite dos termos,
quando habilitado, continua rodando com sua etapa de termos e segue sendo um
portão obrigatório (essa etapa saúda o usuário ao pedir consentimento). Se tanto
`first-contact` quanto `terms-acceptance` estiverem desligados, não há nada para
fazer no onboarding e o agente de boas-vindas nunca é chamado. O ciclo de gestão
de persona (`interaction-assessment`) não muda — ele continua refinando
preferências e regionalidade; só a declaração de nome/função é pulada.

## Resolução de modelos

Os modelos são configurados principalmente por variáveis de ambiente:

| Variável de ambiente | Descrição |
|---|---|
| `PRIMARY_MODEL_PROVIDER` | `google` ou `ollama` |
| `PRIMARY_MODEL_ID` | ex.: `gemini-3.5-flash-lite` |
| `FALLBACK_MODEL_PROVIDER` / `FALLBACK_MODEL_ID` | Modelo de fallback opcional |
| `GOOGLE_API_KEY` | Obrigatória para o provedor `google` |
| `OLLAMA_API_KEY` / `OLLAMA_HOST` | Para o provedor `ollama` |

O bloco `models` do manifesto sobrescreve essas variáveis por app:

```yaml
models:
  primary: { provider: google, id: gemini-3.5-flash-lite }
  fallback: { provider: ollama, id: gemma4:31b-cloud }
```

Chaves opcionais por modelo e dentro de `models`:

| Chave | Significado |
|---|---|
| `models.<primary\|fallback>.thinking` | `off`, `minimal`, `low`, `medium`, `high` ou um orçamento inteiro de tokens |
| `models.routes.<nome>` | Modelo extra nomeado (`provider`, `id`, `thinking` opcional); liga o roteamento |
| `models.router.evaluator` / `.options` | Qual avaliador registrado escolhe a rota, e suas opções |

```yaml
models:
  primary: { provider: google, id: gemini-3.5-flash-lite }
  routes:
    heavy: { provider: google, id: gemini-3.5-pro, thinking: high }
  router: { evaluator: heuristic, options: { min_chars: 500 } }
```

Veja [Modelos](/pt/guide/models#roteamento-modelo-leve-e-modelo-pesado) para a
semântica. Valores inválidos falham quando o manifesto carrega.

`provider` aceita qualquer nome registrado, não só `google` e `ollama`; veja
[Modelos](/pt/guide/models#provedores) para escrever e registrar o seu.

## Card do agente A2A

Bloco `a2a` opcional que personaliza o Agent Card servido pelo
[interface A2A](/pt/guide/interfaces#a2a-embutida). Sem ele, o card usa o nome
do manifesto e uma skill padrão `chat`.

```yaml
a2a:
  description: Responde perguntas sobre o framework Semente.
  version: 1.0.0
  skills:
    - id: semente-docs-qa
      name: Perguntas e respostas sobre a doc do Semente
      description: Explica conceitos do Semente e cita a documentação.
      tags: [docs, semente]
      examples: [O que é o Harness?]
```

## Pino de localização do WhatsApp

Bloco `whatsapp` opcional. `location_pin` escolhe o `FeatureSource` e o tipo de feição que um pino de
localização recebido no WhatsApp cadastra; ambos são validados na inicialização. Os parâmetros do
construtor `Whatsapp(...)` o sobrescrevem. Veja [Canais](/pt/guide/channels#pinos-de-localizacao).

```yaml
whatsapp:
  location_pin:
    source: plots        # chave de um FeatureSource registrado
    feature_type: farm   # opcional quando há exatamente um tipo de feição declarado
```

## Variáveis de ambiente

O Semente lê a configuração de um arquivo `.env` no diretório de trabalho
(carregado via `python-dotenv`).

| Variável | Finalidade |
|---|---|
| `APP_ENV` | `development` (padrão), `stagging` ou `production` |
| `DATABASE_TYPE` | `sqlite` (dev) ou `postgres` (prod) |
| `SEMENTE_MANIFEST` | Caminho do manifesto (padrão `semente.yaml`) |
| `SEMENTE_ENGINE` | Engine quando o manifesto não tem campo `engine` (`agno`, `adk`, `bare`) |
| `SEMENTE_DEMO` | Definida por `semente launch streamlit --demo`; inicia o domínio de demonstração embutido |
| `SEMENTE_PROPERTY_SOURCES` | Chaves das fontes de propriedade separadas por vírgula; sobrescreve o `property_sources` do manifesto |
| `SEMENTE_PROMPTS_DIR` | Diretório de prompts (sobrescrito pelo `prompts_dir` do manifesto) |
| `TTS_MODEL` | ID do modelo TTS (padrão `gemini-3.1-flash-tts-preview`) |
| `POSTGRES_*` | Conexão PostgreSQL (prod) |
| `PGVECTOR_*` | Conexão PgVector (base de conhecimento) |
| `WHATSAPP_*` | Credenciais da WhatsApp Business API |
| `VALKEY_*` | Valkey/Redis (debouncing do WhatsApp, prod) |
| `A2A_API_KEY` | Chave opcional que protege `POST /a2a` |
| `A2A_PUBLIC_URL` | URL pública base anunciada no Agent Card |
| `GEE_*` | Conta de serviço do Earth Engine (domínios geoespaciais) |
| `S3_*` | Armazenamento compatível com S3 (mídia, prod) |

Veja o `.env.example` no repositório para a lista completa.
