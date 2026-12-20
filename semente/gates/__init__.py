"""Gates — governance of the loop, where the harness pauses or transforms state.

Categories:

- ``permission/`` — human-in-the-loop approvals (tool calls, outbound actions).
- ``policy/`` — safety policy: guardrails/PII, prompt injection, DLP, peers.
- ``quality/`` — eval gates: schema validation, grounding, regression checks.
- ``budget/`` — turn/token/cost ceilings and network/filesystem sandbox.

Gates are distinct from *interfaces* (contracts) and *channels* (transports).
The onboarding/terms decision still lives inside the harness today; it is a
candidate to move here.
"""
