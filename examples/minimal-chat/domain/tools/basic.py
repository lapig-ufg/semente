"""Basic example tools."""

from semente import tool


@tool(description="Echo the given message back to the user.")
def echo(message: str) -> str:
    """Return the message unchanged — an example tool to replace."""
    return f"Echo: {message}"
