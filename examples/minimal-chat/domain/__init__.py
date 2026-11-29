"""minimal-chat domain — the DomainSpec Semente assembles into the app.

Besides the example tool, this domain declares input guardrails: they run on
every user input (pipeline, channel doors, persistence) and redact sensitive
spans or block the turn. See docs: Guardrails.
"""

import json
import re

from semente import tool
from semente.context import Context as RunContext
from semente.domain import DomainSpec
from semente.guardrails import (
    EmailGuardrail,
    GuardrailContext,
    GuardrailResult,
    RegexGuardrail,
)


@tool(description="Echo the given message back to the user.")
def echo(message: str) -> str:
    """Return the message unchanged — an example tool to replace."""
    return f"Echo: {message}"


@tool(
    description=(
        "Prints the GeoJSON of the current run's GeoInput to the server "
        "terminal. Use this when the user asks to print, show, inspect or "
        "debug the GeoJSON/geospatial input."
    )
)
def print_geojson(run_context: RunContext) -> str:
    """Print the current GeoInput GeoJSON to the terminal for inspection."""
    geo = run_context.input.geo
    if geo is None:
        return "No GeoInput was found for this run."

    print(
        f"=== GeoInput id={geo.id} source={geo.source} "
        f"filename={geo.filename} ===",
        flush=True,
    )
    print(json.dumps(geo.geojson, indent=2, ensure_ascii=False), flush=True)
    return f"GeoJSON for '{geo.id}' printed to the terminal."


class PhoneGuardrail(RegexGuardrail):
    """Redacts phone numbers — an example of a custom regex guard."""

    name = "phone"
    marker = "[PHONE_HIDDEN]"
    patterns = (
        # Brazilian-style formatting: area code + 4 or 5 digits + last 4.
        re.compile(r"(?<!\d)\d{2}[ -]\d{4,5}[ -]?\d{4}(?!\d)"),
    )


_CREDENTIALS_RE = re.compile(r"(?i)\b(password|passwd|senha)\b")


class CredentialsBlocker(RegexGuardrail):
    """Demonstrates the blocking path: refuse messages with credentials.

    Unlike the redaction guards above, this one returns ``blocked=True`` —
    the harness answers with ``response`` and the agent never runs the turn.
    """

    name = "credentials"

    def redact(self, context: GuardrailContext) -> GuardrailResult:
        if _CREDENTIALS_RE.search(context.text or ""):
            return GuardrailResult(
                text=context.text,
                blocked=True,
                response=(
                    "For security, I can't process messages containing "
                    "credentials (passwords). Please rephrase without them."
                ),
            )
        return GuardrailResult(text=context.text)


domain_spec = DomainSpec(
    name="minimal-chat",
    tools=[echo, print_geojson],
    guardrails=[PhoneGuardrail(), EmailGuardrail(), CredentialsBlocker()],
)