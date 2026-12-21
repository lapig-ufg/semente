"""Engine-neutral reading of a ``thinking`` setting.

``thinking`` is ``None`` (do not touch the model), ``"off"``, a level
(``"minimal"|"low"|"medium"|"high"``) or an int token budget. These helpers
turn it into what each vendor API takes; the backends apply the result.
"""

from __future__ import annotations


def gemini_thinking(thinking: str | int | None) -> tuple[str | None, int | None]:
    """``(thinking_level, thinking_budget)`` for Gemini; both None when unset.

    A level string maps to ``thinking_level`` (Gemini 3.x), ``"off"`` and ints
    map to ``thinking_budget`` (Gemini 2.5). Matching the setting to the model
    generation is the user's responsibility.
    """
    if thinking is None:
        return None, None
    if thinking == "off":
        return None, 0
    if isinstance(thinking, int) and not isinstance(thinking, bool):
        return None, thinking
    return str(thinking), None


def ollama_think(thinking: str | int | None) -> bool | None:
    """Ollama's ``think`` flag: False for off/0, True for anything else set."""
    if thinking is None:
        return None
    if thinking == "off" or thinking == 0:
        return False
    return True
