# Logging & observability

Semente logs through the engine-neutral facade `semente.logging` (never the
engine's logger), so a domain can log the same way on `agno`, `adk`, and
`bare`. Everything is stdlib `logging`; `semente/configs/logging_config.py`
installs the handlers and the formatter.

## Line format

```
14:02:11 INFO   [wa a1b2c3] turn start user=wa:3f9c12 session=wa:3f9c12 text=87c img=0 aud=0 vid=0 file=2 onboarding=on …
14:02:11 DEBUG  [wa a1b2c3] stage=input_preprocessing start
14:02:11 DEBUG  [wa a1b2c3] tool=print_geojson start args={"run_context": "…"} hooks=1
14:02:11 DEBUG  [wa a1b2c3] tool=print_geojson ok in 3.1ms result="GeoInput id=mapa" media=img:0,aud:0,file:0
14:02:12 INFO   [wa a1b2c3] agent=FarmAgent start model=google/gemini-3.5-flash-lite input=812c tools=4 media=…
14:02:13 INFO   [wa a1b2c3] agent=FarmAgent done in 1210ms content=642c structured=no media=img:0,aud:1 tokens=1204/318
14:02:13 INFO   [wa a1b2c3] turn done in 1840ms content=642c media=img:0,aud:1,file:0
```

- `HH:MM:SS` + a **bold color-coded level label** (`DEBUG` cyan, `INFO` green,
  `WARNING` yellow, `ERROR` red, `CRITICAL` magenta).
- `[wa a1b2c3]` is the **run tag**: every line of a conversation turn carries
  its 8-char run id (and channel when known), so interleaved channel logs can
  be attributed. Continuation lines are indented under the message.
- Every line is one event: `key=value` fields, stable order.

## Levels

| Level | Use |
|---|---|
| `DEBUG` | Per-event detail: stages, agent rounds, tool args/results, payload sizes. Visible when `DEBUG_MODE` is on or `SEMENTE_LOG_FILE=1`. |
| `INFO` | State transitions and outcomes: turn start/done, routing, satisfaction/DPO transitions, agent start/done. ~2–3 lines per turn in production. |
| `WARNING` | Recoverable degradation: fallback model, skipped media, hook short-circuit, dropped message, TTS empty output. |
| `ERROR` | Failure with a traceback. A single traceback is emitted by the layer that owns the failure. |

## Files and environment

| Variable | Effect |
|---|---|
| `NO_COLOR` | Disables ANSI colors. |
| `FORCE_COLOR=1`, `SEMENTE_LOG_COLOR=1` | Forces colors even when piped. |
| `SEMENTE_LOG_FILE=1` | Writes the full DEBUG trail to `logs/semente.log` even when `DEBUG_MODE` is off. |

- **Terminal** — console level is `DEBUG` in `DEBUG_MODE`, else `INFO`.
- **`logs/errors.log`** — every `ERROR`+, rotating 5 MB × 3, full timestamps, no ANSI.
- **`logs/semente.log`** — the full trail (DEBUG+), rotating 5 MB × 3, written
  when `DEBUG_MODE` is on or `SEMENTE_LOG_FILE=1`.

## Writing logs

```python
from semente.logging import log_debug, log_info, log_warning, log_error
from semente.logging import short

log_debug(f"tool={name} start args={short(args)}")  # masked + truncated
log_info("Generating speech", center=True)           # ==== Generating speech ====
try:
    ...
except Exception:
    log_error("step failed", exc_info=True)          # keeps the traceback
```

- `short(value, limit=200)` renders a payload on one line, runs it through the
  active guardrail chain's `mask()` and truncates with `…(Nc)`. Use it for any
  user text, tool argument or tool result.
- `center=True` centers the message between `=` characters across the terminal
  width (`symbol` overrides the filler).
- `log_exception(msg)` always carries the traceback.

## Pipeline instrumentation

- `Harness.run` opens a run context (`bind_run`), logs the turn shape and
  feature flags, routes the turn, and closes with a duration/outcome summary.
- Every pipeline stage is decorated with `stage(name)` and reports
  `stage=<name> start` / `ok in Nms` (`DEBUG`) or `failed` with the traceback
  (`ERROR`).
- Each backend logs its agent runs (`agent=… start/done`, model, tokens,
  rounds, media, structured output) and its tool calls (`tool=… start/ok/fail`,
  args, result, duration, media). The tool seam is shared, so bare and ADK
  produce identical tool logs; agno logs from its tool entrypoint.
- Startup logs the environment, manifest, engine resolution, prompts dir,
  domain inventory and each agent as it is built.

## Debugging a turn

1. Grab the `[run …]` tag from the failing turn.
2. `rg 'a1b2c3' logs/semente.log` → the whole trail for that turn.
3. Look at the last `ERROR` — it carries the traceback and the layer context
   (`stage=…`, `agent=…`, `tool=…`).
4. `logs/errors.log` holds the same errors with full timestamps for alerting.
