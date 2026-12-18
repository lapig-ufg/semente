"""ADK backend adaptation tests — no network, no model calls.

Covers the engine-agnostic seams the ADK backend owns: media bag (A-M),
tool-hook bridge (A-H), and knowledge tool injection (A-K).
"""

import inspect

from semente.backends.adk import _adapt_tool
from semente.backends.toolkit import new_media_bag
from semente.knowledge import build_search_tool
from semente.tools import tool
from semente.tools.types import GeoInput, Image, Input, ToolResult


def test_media_bag_stashes_media_and_returns_text():
    def make_map(feature_id: str) -> ToolResult:
        return ToolResult(
            content="map ready",
            images=[Image(content=b"PNGDATA", mime_type="image/png")],
        )

    bag = new_media_bag()
    adapted = _adapt_tool(make_map, bag)
    out = adapted("f1")

    assert out == "map ready"
    assert len(bag["images"]) == 1
    assert bag["images"][0].mime_type == "image/png"
    assert bag["videos"] == [] and bag["audios"] == [] and bag["files"] == []


def test_media_bag_passes_plain_strings_through():
    def echo(text: str) -> str:
        return text

    bag = new_media_bag()
    adapted = _adapt_tool(echo, bag)
    assert adapted("hi") == "hi"
    assert bag == {"images": [], "videos": [], "audios": [], "files": []}


def _gate_hook(run_context, function_call, arguments):
    """Mimics validate_selected_property_hook: short-circuit when no property."""
    ss = run_context.session_state
    if ss and "all_properties" in ss:
        return function_call(**arguments)
    return "NO_PROPERTY"


def _make_gated_tool():
    @tool(tool_hooks=[_gate_hook])
    def make_map(run_context, feature_id: str) -> ToolResult:
        return ToolResult(
            content=f"map for {feature_id}",
            images=[Image(content=b"X", mime_type="image/png")],
        )

    return make_map


class _FakeToolContext:
    def __init__(self, state):
        self.state = state
        self.user_id = "u"


def test_hook_short_circuits_without_property():
    bag = new_media_bag()
    adapted = _adapt_tool(_make_gated_tool(), bag)
    out = adapted(feature_id="f1", tool_context=_FakeToolContext({}))
    assert out == "NO_PROPERTY"
    assert bag["images"] == []


def test_hook_continues_chain_with_property():
    bag = new_media_bag()
    adapted = _adapt_tool(_make_gated_tool(), bag)
    out = adapted(feature_id="f1", tool_context=_FakeToolContext({"all_properties": [1]}))
    assert out == "map for f1"
    assert len(bag["images"]) == 1


def test_run_input_is_injected_as_managed_param():
    received = []

    @tool()
    def register_geo(run_input: Input) -> ToolResult:
        received.append(run_input)
        return ToolResult(content="ok")

    geo = GeoInput(id="shape", geojson={"type": "Polygon", "coordinates": []})
    run_input = Input(input="registrar", geo=geo)
    adapted = _adapt_tool(register_geo, new_media_bag(), run_input=run_input)

    assert "run_input" not in inspect.signature(adapted).parameters
    assert adapted() == "ok"
    assert received == [run_input]


def test_run_input_is_available_on_tool_context():
    seen = []

    @tool()
    def register_geo(run_context) -> ToolResult:
        seen.append(run_context.input)
        return ToolResult(content="ok")

    run_input = Input(input="registrar")
    adapted = _adapt_tool(
        register_geo, new_media_bag(), run_input=run_input
    )

    assert adapted(tool_context=_FakeToolContext({})) == "ok"
    assert seen == [run_input]


def test_hook_schema_renames_run_context():
    """The visible signature renames run_context -> tool_context (which ADK
    strips from the LLM declaration itself and injects at invocation)."""
    import inspect

    adapted = _adapt_tool(_make_gated_tool(), new_media_bag())
    params = list(inspect.signature(adapted).parameters)
    assert params == ["tool_context", "feature_id"]


def test_knowledge_search_tool_formats_docs():
    class FakeDoc:
        def __init__(self, name, content):
            self.name = name
            self.content = content

        def to_dict(self):
            return {"name": self.name, "content": self.content}

    class FakeKB:
        def search(self, query, **kw):
            return [FakeDoc("d1", "cadastro info")]

    tool_fn = build_search_tool(FakeKB())
    out = tool_fn("como funciona o cadastro?")
    assert "cadastro info" in out

    class EmptyKB:
        def search(self, query, **kw):
            return []

    assert build_search_tool(EmptyKB())("x") == "No documents found"


if __name__ == "__main__":
    test_media_bag_stashes_media_and_returns_text()
    test_media_bag_passes_plain_strings_through()
    test_hook_short_circuits_without_property()
    test_hook_continues_chain_with_property()
    test_hook_schema_renames_run_context()
    test_knowledge_search_tool_formats_docs()
    print("ADK backend tests OK")
