# Gates

A **gate** is app governance inside the harness. It can inspect a turn,
rewrite its text, or block it — before the agent runs (`INPUT`) or before the
reply is delivered (`OUTPUT`).

Gates are registered as code and enabled by name; the manifest never defines
them.

## Contract

```python
from semente.gates import Gate, GateContext, GatePhase, GateResult


class MaxLengthGate(Gate):
    name = "max-length"
    phases = (GatePhase.INPUT,)

    def __init__(self, max_chars: int = 280):
        self.max_chars = max_chars

    def evaluate(self, context: GateContext) -> GateResult:
        if len(context.text) > self.max_chars:
            return GateResult(
                text=context.text,
                blocked=True,
                response="Message too long. Please shorten it.",
            )
        return GateResult(text=context.text)
```

`GateContext` carries `phase`, `text`, `session_state`, `user_id`, `channel`
and a free-form `metadata` dict. `GateResult` carries the (possibly rewritten)
`text`, `blocked`, and the user-facing `response` when blocked.

## Register and enable

```python
from semente.build import build_app

app = build_app("semente.yaml", gates=[MaxLengthGate(280)])
```

```yaml
gates: [max-length]
```

The manifest and `DomainSpec.gates` only enable/disable registered names. An
empty list means "no restriction"; when both lists are non-empty, a gate must
be listed in both. Registered but disabled gates are inert.

## Phases

| Phase | When | On block | On rewrite |
|---|---|---|---|
| `INPUT` | after input preprocessing, before guardrails/onboarding | the agent never runs; `response` is the reply | the rewritten text continues through guardrails and the agent |
| `OUTPUT` | after the reply is assembled and synthesized, before persistence | the reply is replaced and media is cleared | the content is replaced; generated audio is cleared (no re-synthesis yet) |

Gates run in list order; the first block stops the chain.

## Gates vs. guardrails

- **Guardrails** (`DomainSpec.guardrails`) are the built-in input privacy
  policy: PII redaction/blocking, shared by the pipeline, channel doors,
  media-derived text and persistence.
- **Gates** are the general governance seam: length limits, policy checks,
  and (later) permission/tool approvals.

They compose: `INPUT` gates run first, then the guardrail chain.

## Example

`examples/minimal-chat/app/gates.py` — a `MaxLengthGate` wired in `main.py`.
The example channel runs it through `POST /simple/run`; send a long message
and the gate returns the refusal without calling the agent.
