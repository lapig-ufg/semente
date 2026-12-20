# Gates

A **gate** is app governance inside the harness. It can inspect a turn,
rewrite its text, or block it — before the agent runs (`INPUT`) or before the
reply is delivered (`OUTPUT`).

Gates are registered as code and enabled by name; the manifest never defines
them.

## Contract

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
                response="Please avoid all-caps messages.",
            )
        return GateResult(text=context.text)
```

`GateContext` carries `phase`, `text`, `session_state`, `user_id`, `channel`
and a free-form `metadata` dict. `GateResult` carries the (possibly rewritten)
`text`, `blocked`, and the user-facing `response` when blocked.

## Register and enable

```python
from semente.build import build_app

app = build_app("semente.yaml", gates=[NoShoutingGate()])
```

```yaml
gates: [no-shouting]
```

The manifest and `DomainSpec.gates` only enable/disable registered names. An
empty list means "no restriction"; when both lists are non-empty, a gate must
be listed in both. Registered but disabled gates are inert.

## Built-in gate

`max-length` ships with Semente and can be enabled with the manifest alone —
no instance is needed:

```yaml
gates: [max-length]
```

It is imported automatically (`semente.gates.budget.MaxLengthGate`). Pass an
instance only when you want a different limit or response:

```python
from semente.gates.budget import MaxLengthGate

app = build_app("semente.yaml", gates=[MaxLengthGate(max_chars=500)])
```

Custom gates still need to be passed in code.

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

`examples/minimal-chat` enables the built-in `max-length` gate from
`semente.yaml` and runs it through the example channel:
`POST /simple/run` with a long message returns the refusal without calling
the agent.
