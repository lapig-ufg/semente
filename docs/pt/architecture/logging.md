# Logging e observabilidade

O Semente registra logs pela fachada neutra de engine `semente.logging` (nunca
pelo logger da engine), então um domínio registra da mesma forma em `agno`,
`adk` e `bare`. Tudo usa o `logging` da stdlib; o
`semente/configs/logging_config.py` instala os handlers e o formatador.

## Formato da linha

```
14:02:11 INFO   [wa a1b2c3] turn start user=wa:3f9c12 session=wa:3f9c12 text=87c img=0 aud=0 vid=0 file=2 onboarding=on …
14:02:11 DEBUG  [wa a1b2c3] stage=input_preprocessing start
14:02:11 DEBUG  [wa a1b2c3] tool=print_geojson start args={"run_context": "…"} hooks=1
14:02:11 DEBUG  [wa a1b2c3] tool=print_geojson ok in 3.1ms result="GeoInput id=mapa" media=img:0,aud:0,file:0
14:02:12 INFO   [wa a1b2c3] agent=FarmAgent start model=google/gemini-3.5-flash-lite input=812c tools=4 media=…
14:02:13 INFO   [wa a1b2c3] agent=FarmAgent done in 1210ms content=642c structured=no media=img:0,aud:1 tokens=1204/318
14:02:13 INFO   [wa a1b2c3] turn done in 1840ms content=642c media=img:0,aud:1,file:0
```

- `HH:MM:SS` + um **rótulo de nível em negrito e colorido** (`DEBUG` ciano,
  `INFO` verde, `WARNING` amarelo, `ERROR` vermelho, `CRITICAL` magenta).
- `[wa a1b2c3]` é a **tag de execução**: toda linha de um turno carrega o id de
  8 caracteres da execução (e o canal quando conhecido), então logs
  intercalados de canais diferentes podem ser atribuídos. As linhas de
  continuação são indentadas sob a mensagem.
- Cada linha é um evento: campos `key=value`, ordem estável.

## Níveis

| Nível | Uso |
|---|---|
| `DEBUG` | Detalhe por evento: etapas, rodadas do agente, argumentos/resultados de ferramentas, tamanhos. Visível com `DEBUG_MODE` ligado ou `SEMENTE_LOG_FILE=1`. |
| `INFO` | Transições e desfechos: início/fim do turno, roteamento, satisfação/DPO, início/fim de agente. ~2–3 linhas por turno em produção. |
| `WARNING` | Degradação recuperável: modelo de fallback, mídia ignorada, hook que interrompeu a cadeia, mensagem descartada, TTS vazio. |
| `ERROR` | Falha com traceback. Um único traceback é emitido pela camada dona da falha. |

## Arquivos e ambiente

| Variável | Efeito |
|---|---|
| `NO_COLOR` | Desativa cores ANSI. |
| `FORCE_COLOR=1`, `SEMENTE_LOG_COLOR=1` | Força cores mesmo em pipe. |
| `SEMENTE_LOG_FILE=1` | Escreve a trilha DEBUG completa em `logs/semente.log` mesmo com `DEBUG_MODE` desligado. |

- **Terminal** — nível do console é `DEBUG` em `DEBUG_MODE`, senão `INFO`.
- **`logs/errors.log`** — todo `ERROR`+, rotativo 5 MB × 3, timestamp completo, sem ANSI.
- **`logs/semente.log`** — a trilha completa (DEBUG+), rotativa 5 MB × 3,
  escrita quando `DEBUG_MODE` está ligado ou `SEMENTE_LOG_FILE=1`.

## Escrevendo logs

```python
from semente.logging import log_debug, log_info, log_warning, log_error
from semente.logging import short

log_debug(f"tool={name} start args={short(args)}")  # mascarado + truncado
log_info("Generating speech", center=True)           # ==== Generating speech ====
try:
    ...
except Exception:
    log_error("step failed", exc_info=True)          # mantém o traceback
```

- `short(value, limit=200)` renderiza um payload em uma linha, passa pelo
  `mask()` da cadeia de guardrails ativa e trunca com `…(Nc)`. Use para texto
  do usuário, argumentos e resultados de ferramentas.
- `center=True` centraliza a mensagem entre caracteres `=` na largura do
  terminal (`symbol` troca o preenchimento).
- `log_exception(msg)` sempre carrega o traceback.

## Instrumentação do pipeline

- `Harness.run` abre um contexto de execução (`bind_run`), registra o formato do
  turno e as features, roteia e fecha com um resumo de duração/desfecho.
- Cada etapa do pipeline usa `stage(name)` e reporta `stage=<name> start` /
  `ok in Nms` (`DEBUG`) ou `failed` com traceback (`ERROR`).
- Cada backend registra suas execuções de agente (`agent=… start/done`, modelo,
  tokens, rodadas, mídia, saída estruturada) e suas chamadas de ferramenta
  (`tool=… start/ok/fail`, argumentos, resultado, duração, mídia). A costura de
  ferramentas é compartilhada, então bare e ADK produzem logs idênticos; o agno
  registra no entrypoint da ferramenta.
- A inicialização registra ambiente, manifesto, resolução de engine, diretório
  de prompts, inventário do domínio e cada agente conforme é construído.

## Depurando um turno

1. Pegue a tag `[run …]` do turno com falha.
2. `rg 'a1b2c3' logs/semente.log` → a trilha inteira daquele turno.
3. Veja o último `ERROR` — ele carrega o traceback e o contexto da camada
   (`stage=…`, `agent=…`, `tool=…`).
4. `logs/errors.log` guarda os mesmos erros com timestamp completo para alertas.
