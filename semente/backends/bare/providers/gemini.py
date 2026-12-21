"""Gemini provider — google-genai client, no framework.

Model/key resolution follows the engine-neutral convention (see
``backends/agno/models.py``): ``config`` resolves key + model id, this module
turns them into a ``genai.Client`` and speaks the vendor's API.

Strongly typed end to end: semente ``Tool``s become
``FunctionDeclaration``s (reusing the shared ``tool_schema`` seam for the
JSON schema), responses are parsed off typed ``Content``/``Part`` objects,
and the model's turn is echoed back verbatim — preserving Gemini 3
``thought_signature`` parts — before typed ``FunctionResponse`` parts.
"""

from __future__ import annotations

from time import perf_counter

from semente.backends.bare.providers.base import GenerateResult, Provider, ToolCall
from semente.backends.toolkit import tool_schema
from semente.configs.config import config
from semente.logging import is_enabled, log_debug, log_error
from semente.models.thinking import gemini_thinking
from semente.tools.types import Tool


def _function_declaration(tool: Tool):
    """Semente Tool -> typed genai FunctionDeclaration.

    ``parameters_json_schema`` takes a raw JSON schema, so the shared
    engine-neutral ``tool_schema`` seam feeds straight in.
    """
    from google.genai.types import FunctionDeclaration

    schema = tool_schema(tool)
    return FunctionDeclaration(
        name=schema["name"],
        description=schema["description"] or None,
        parameters_json_schema=schema["parameters"],
    )


def _extract_usage(resp) -> dict | None:
    """Vendor usage metadata -> provider-neutral token dict (None counts dropped)."""
    um = getattr(resp, "usage_metadata", None)
    if um is None:
        return None
    mapping = {
        "input_tokens": um.prompt_token_count,
        "output_tokens": um.candidates_token_count,
        "total_tokens": um.total_token_count,
        "reasoning_tokens": um.thoughts_token_count,
        "cache_read_tokens": um.cached_content_token_count,
        "tool_use_prompt_tokens": um.tool_use_prompt_token_count,
    }
    return {k: int(v) for k, v in mapping.items() if v is not None}


def _parse_response(resp) -> GenerateResult:
    """Typed response -> GenerateResult (text, calls, verbatim turn, usage)."""
    from google.genai.types import Content, FunctionCall, Part

    content: Content | None = None
    parts = []
    for candidate in getattr(resp, "candidates", None) or []:
        if getattr(candidate, "content", None) is not None:
            content = candidate.content
            parts.extend(content.parts or [])
            break

    text = "".join(p.text for p in parts if getattr(p, "text", None))
    calls = [
        ToolCall(id=fc.id, name=fc.name, args=dict(fc.args or {}))
        for p in parts
        if (fc := getattr(p, "function_call", None)) is not None
        and isinstance(fc, FunctionCall)
    ]
    turn = content if (calls or text) else None
    return GenerateResult(text=text, tool_calls=calls, turn=turn, usage=_extract_usage(resp))


def _media_parts(media: list[dict] | None) -> list:
    """Provider-neutral part dicts -> typed genai parts.

    Bytes ride ``inline_data`` (``Blob``); urls ride ``file_data``
    (``FileData.file_uri``). Vendor objects stay inside this module (D4).
    """
    from google.genai.types import Blob, FileData, Part

    parts: list = []
    for m in media or []:
        if m.get("data") is not None:
            parts.append(
                Part(
                    inline_data=Blob(
                        data=m["data"],
                        mime_type=m.get("mime_type") or "application/octet-stream",
                    )
                )
            )
        elif m.get("url"):
            parts.append(
                Part(
                    file_data=FileData(
                        file_uri=m["url"],
                        mime_type=m.get("mime_type") or None,
                    )
                )
            )
    return parts


def _thinking_config(thinking):
    """``ThinkingConfig`` for a ``thinking`` setting, or None when unset."""
    from google.genai.types import ThinkingConfig

    level, budget = gemini_thinking(thinking)
    if level is not None:
        return ThinkingConfig(thinking_level=level.upper())
    if budget is not None:
        return ThinkingConfig(thinking_budget=budget)
    return None


class GeminiProvider(Provider):
    name = "gemini"

    def __init__(
        self,
        api_key: str | None = None,
        model_id: str | None = None,
        thinking: str | int | None = None,
    ):
        from google import genai

        api_key = api_key or config.GOOGLE_API_KEY
        if api_key is None:
            raise ValueError("GOOGLE_API_KEY environment variable must be set.")
        self.api_key = api_key
        self.default_model = model_id or config.PRIMARY_MODEL_ID
        self.thinking = thinking
        self._client = genai.Client(api_key=api_key)

    def _with_thinking(self, config):
        """Add the thinking config when set; with None the config is untouched."""
        from google.genai.types import GenerateContentConfig

        thinking_config = _thinking_config(self.thinking)
        if thinking_config is None:
            return config
        config = config or GenerateContentConfig()
        config.thinking_config = thinking_config
        return config

    def generate(
        self,
        system: str,
        message: str | None = None,
        model_id: str | None = None,
        tools: list[Tool] | None = None,
        history: list | None = None,
        media: list[dict] | None = None,
    ) -> GenerateResult:
        from google.genai.types import Content, GenerateContentConfig, Part, Tool as GenaiTool

        model = model_id or self.default_model
        config = GenerateContentConfig(system_instruction=system) if system else None
        if tools:
            declarations = [_function_declaration(t) for t in tools]
            config = config or GenerateContentConfig()
            config.tools = [GenaiTool(function_declarations=declarations)]
        config = self._with_thinking(config)

        contents: list = list(history or [])
        if message is not None or media:
            parts: list = [Part(text=message)] if message is not None else []
            parts.extend(_media_parts(media))
            contents.append(Content(role="user", parts=parts))

        if is_enabled():
            log_debug(
                f"provider=gemini model={model} request contents={len(contents)} "
                f"tools={len(tools or [])} media={len(media or [])} "
                f"system={len(system or '')}c"
            )
        started = perf_counter()
        try:
            resp = self._client.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )
        except Exception as error:
            # The agent adapter logs the traceback; this line names the model
            # and the request shape.
            log_error(
                f"provider=gemini model={model} request failed after "
                f"{(perf_counter() - started) * 1000:.0f}ms "
                f"contents={len(contents)} error={type(error).__name__}: {error}"
            )
            raise
        result = _parse_response(resp)
        if is_enabled():
            log_debug(
                f"provider=gemini model={model} response in "
                f"{(perf_counter() - started) * 1000:.0f}ms "
                f"text={len(result.text)}c calls={[c.name for c in result.tool_calls]} "
                f"usage={result.usage or {}}"
            )
        return result

    async def agenerate(
        self,
        system: str,
        message: str | None = None,
        model_id: str | None = None,
        tools: list[Tool] | None = None,
        history: list | None = None,
        media: list[dict] | None = None,
    ) -> GenerateResult:
        from google.genai.types import Content, GenerateContentConfig, Part, Tool as GenaiTool

        model = model_id or self.default_model
        config = GenerateContentConfig(system_instruction=system) if system else None
        if tools:
            declarations = [_function_declaration(t) for t in tools]
            config = config or GenerateContentConfig()
            config.tools = [GenaiTool(function_declarations=declarations)]
        config = self._with_thinking(config)

        contents: list = list(history or [])
        if message is not None or media:
            parts: list = [Part(text=message)] if message is not None else []
            parts.extend(_media_parts(media))
            contents.append(Content(role="user", parts=parts))

        if is_enabled():
            log_debug(
                f"provider=gemini model={model} request contents={len(contents)} "
                f"tools={len(tools or [])} media={len(media or [])} "
                f"system={len(system or '')}c"
            )
        started = perf_counter()
        try:
            resp = await self._client.aio.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )
        except Exception as error:
            log_error(
                f"provider=gemini model={model} request failed after "
                f"{(perf_counter() - started) * 1000:.0f}ms "
                f"contents={len(contents)} error={type(error).__name__}: {error}"
            )
            raise
        result = _parse_response(resp)
        if is_enabled():
            log_debug(
                f"provider=gemini model={model} response in "
                f"{(perf_counter() - started) * 1000:.0f}ms "
                f"text={len(result.text)}c calls={[c.name for c in result.tool_calls]} "
                f"usage={result.usage or {}}"
            )
        return result

    def user_turn(self, message: str, media: list[dict] | None = None) -> Content:
        from google.genai.types import Content, Part

        parts: list = [Part(text=message)] if message is not None else []
        parts.extend(_media_parts(media))
        return Content(role="user", parts=parts)

    def tool_results_turn(self, outputs: list[tuple[ToolCall, str]]) -> list:
        """Typed function-response parts for the executed tool calls."""
        from google.genai.types import Content, FunctionResponse, Part

        return [
            Content(
                role="user",
                parts=[
                    Part(
                        function_response=FunctionResponse(
                            id=call.id, name=call.name, response={"result": output}
                        )
                    )
                    for call, output in outputs
                ],
            )
        ]