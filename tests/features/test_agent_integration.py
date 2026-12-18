"""Harness wiring: a manifest with feature_types reaches the agent as instructions + CRUD tools."""

import json

import pytest

from semente.agents.build_agent import build_agent
from semente.backends.base import AgentInput
from semente.backends.bare.providers.base import GenerateResult, ToolCall
from semente.domain import DomainSpec
from semente.features import manager as manager_module
from semente.features.store import InMemoryFeatureStore
from semente.manifest import Manifest
from semente.tools.types import GeoInput, Input
from tests.test_bare_myagent import _FakeProvider

SQUARE = {"type": "Polygon", "coordinates": [[[-49.27, -16.61], [-49.26, -16.61], [-49.26, -16.60], [-49.27, -16.60], [-49.27, -16.61]]]}
YAML = """\
name: t
engine: {engine}
{extra}feature_types:
  farm:
    description: A rural property
    attributes:
      owner_name: {{type: str, required: true, description: Owner's name}}
      herd_size: {{type: int, default: 0, description: Head of cattle}}
      crop: {{type: str, choices: [soy, corn, pasture]}}
"""
CRUD = {"create_feature", "get_feature", "list_features", "update_feature", "delete_feature"}


@pytest.fixture
def store(monkeypatch):
    shared = InMemoryFeatureStore()
    monkeypatch.setattr(manager_module, "_default_store", lambda: shared)
    return shared


def manifest(tmp_path, engine="bare", extra=""):
    (tmp_path / "semente.yaml").write_text(YAML.format(engine=engine, extra=extra), encoding="utf-8")
    return Manifest.load(tmp_path / "semente.yaml")


def test_description_reaches_the_model_and_the_tool_creates_a_feature(tmp_path, store):
    agent = build_agent(DomainSpec(name="t"), manifest(tmp_path))
    args = {"feature_type": "farm", "attributes_json": '{"owner_name": "Ana", "crop": "soy"}'}
    provider = _FakeProvider([
        GenerateResult(tool_calls=[ToolCall(id="c1", name="create_feature", args=args)], turn="model-turn"),
        GenerateResult(text="Registered."),
    ])
    agent.provider = provider
    geo = GeoInput(id="plot", geojson={"type": "Feature", "properties": {}, "geometry": SQUARE})
    turn = agent.run(AgentInput(text="register my farm", user_id="u1", session_state={}, run_input=Input(input="x", geo=geo)))

    assert turn.content == "Registered."
    system = provider.calls[0]["system"]
    assert "<feature_types>" in system and "- farm: A rural property." in system
    assert "herd_size: int, default 0 — Head of cattle" in system
    assert "crop: str, one of soy|corn|pasture" in system and "Sources (priority order): buffer." in system
    (stored,) = store.list(owner_id="u1")
    assert stored.attributes == {"owner_name": "Ana", "herd_size": 0, "crop": "soy"} and stored.source == "geo_input"
    outputs = provider.calls[1]["history"][2]["outputs"]
    assert json.loads(outputs[0][1])["feature"]["id"] == stored.id


def test_tools_are_exposed_to_the_provider(tmp_path, store):
    agent = build_agent(DomainSpec(name="t"), manifest(tmp_path))
    names = {t.name for t in agent.tools}
    assert CRUD <= names


def test_manifest_without_feature_types_changes_nothing(tmp_path, store):
    (tmp_path / "semente.yaml").write_text("name: t\nengine: bare\n", encoding="utf-8")
    agent = build_agent(DomainSpec(name="t"), Manifest.load(tmp_path / "semente.yaml"))
    provider = _FakeProvider(["hi"])
    agent.provider = provider
    agent.run(AgentInput(text="hello", session_state={}))
    assert "<feature_types>" not in provider.calls[0]["system"]
    assert not (agent.tools or [])
    with pytest.raises(RuntimeError):
        manager_module.get_manager()


@pytest.mark.parametrize("engine", ["agno", "adk"])
def test_other_engines_build_with_tools_and_instructions(tmp_path, store, engine):
    pytest.importorskip("agno" if engine == "agno" else "google.adk")
    agent = build_agent(DomainSpec(name="t"), manifest(tmp_path, engine=engine))
    dump = repr(vars(agent)) + repr(getattr(agent, "_agent", None))
    for name in CRUD:
        assert name in dump
    assert "<feature_types>" in dump


def test_geo_file_in_manifest_is_described_to_the_agent(tmp_path, store):
    gpd = pytest.importorskip("geopandas")
    from shapely.geometry import Polygon

    gpd.GeoDataFrame({"id": ["a"]}, geometry=[Polygon(SQUARE["coordinates"][0])], crs=4326).to_file(tmp_path / "p.geojson", driver="GeoJSON")
    agent = build_agent(DomainSpec(name="t"), manifest(tmp_path, extra="property_sources: [plots, buffer]\ngeo_files:\n  plots: p.geojson\n"))
    provider = _FakeProvider(["ok"])
    agent.provider = provider
    agent.run(AgentInput(text="hi", session_state={}))
    assert "plots (geo file, 1 polygons), buffer" in provider.calls[0]["system"]


def test_geo_files_load_at_startup_even_without_feature_types(tmp_path, store):
    """Declared geo files fail fast and register as sources whether or not feature_types is declared."""
    (tmp_path / "semente.yaml").write_text("name: t\nengine: bare\ngeo_files:\n  plots: gone.geojson\n", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="gone.geojson"):
        build_agent(DomainSpec(name="t"), Manifest.load(tmp_path / "semente.yaml"))

    gpd = pytest.importorskip("geopandas")
    from shapely.geometry import Polygon
    from semente.property_sources import enabled_sources

    gpd.GeoDataFrame({"id": ["a"]}, geometry=[Polygon(SQUARE["coordinates"][0])], crs=4326).to_file(tmp_path / "p.geojson", driver="GeoJSON")
    (tmp_path / "semente.yaml").write_text("name: t\nengine: bare\nproperty_sources: [plots]\ngeo_files:\n  plots: p.geojson\n", encoding="utf-8")
    loaded = Manifest.load(tmp_path / "semente.yaml")
    build_agent(DomainSpec(name="t"), loaded)
    assert [s.key for s in enabled_sources(loaded)] == ["plots"]
