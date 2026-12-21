import json

import pytest

from semente.backends.toolkit import StateContext, run_tool, tool_schema
from semente.features.manager import FeatureManager
from semente.features.model import parse_feature_types
from semente.features.sources import feature_source
from semente.features.store import InMemoryFeatureStore
from semente.features.tools import feature_tools
from semente.tools.types import GeoInput, Input

SQUARE = {"type": "Polygon", "coordinates": [[[-49.27, -16.61], [-49.26, -16.61], [-49.26, -16.60], [-49.27, -16.60], [-49.27, -16.61]]]}
BIG = {"type": "Polygon", "coordinates": [[[-49.3, -16.7], [-49.1, -16.7], [-49.1, -16.5], [-49.3, -16.5], [-49.3, -16.7]]]}
TYPES = parse_feature_types({"farm": {"attributes": {
    "owner_name": {"type": "str", "required": True}, "herd_size": {"type": "int", "default": 0}}}})


@pytest.fixture
def tools():
    source = feature_source("hook", register=False)(lambda lat, lon: SQUARE if lat > -17 else None)
    manager = FeatureManager(TYPES, InMemoryFeatureStore(), sources=lambda: [source])
    return {t.name: t for t in feature_tools(manager)}


def ctx(user="u1", geo=None):
    return StateContext({}, user_id=user, run_input=Input(geo=geo))


def call(tools, name, args, context=None):
    return json.loads(run_tool(tools[name], args, context or ctx(), {"images": [], "audios": [], "videos": [], "files": []}))


def fc(geometry):
    return GeoInput(id="plot", geojson={"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": geometry}]})


def test_tool_names_and_schemas_are_engine_safe(tools):
    assert set(tools) == {"create_feature", "get_feature", "list_features", "update_feature", "delete_feature"}
    for t in tools.values():
        schema = tool_schema(t)
        assert t.description.strip()
        assert "run_context" not in schema["parameters"]["properties"]
        assert all(p["type"] != "object" for p in schema["parameters"]["properties"].values())
    props = tool_schema(tools["create_feature"])["parameters"]
    assert props["required"] == ["feature_type"] and props["properties"]["latitude"] == {"type": "number"}


def test_create_by_point_then_read_update_delete(tools):
    out = call(tools, "create_feature", {"feature_type": "farm", "name": "Alpha",
                                         "attributes_json": '{"owner_name": "Ana"}', "latitude": -16.605, "longitude": -49.265})
    feature = out["feature"]
    assert feature["source"] == "hook" and feature["name"] == "Alpha" and feature["attributes"]["herd_size"] == 0
    assert "coordinates" not in json.dumps(feature)  # compact: no full geometry for the model
    fid = feature["id"]
    assert call(tools, "get_feature", {"feature_id": fid})["feature"]["id"] == fid
    assert call(tools, "list_features", {})["count"] == 1
    assert call(tools, "list_features", {"feature_type": "other"})["count"] == 0
    upd = call(tools, "update_feature", {"feature_id": fid, "attributes_json": '{"herd_size": 7}'})
    assert upd["feature"]["attributes"] == {"owner_name": "Ana", "herd_size": 7} and upd["feature"]["name"] == "Alpha"
    assert call(tools, "delete_feature", {"feature_id": fid}) == {"deleted": fid}
    assert "not found" in call(tools, "get_feature", {"feature_id": fid})["error"]


def test_create_from_geo_input_and_update_geometry(tools):
    out = call(tools, "create_feature", {"feature_type": "farm", "attributes_json": '{"owner_name": "Ana"}'},
               ctx(geo=fc(SQUARE)))["feature"]
    assert out["source"] == "geo_input" and out["geometry_type"] == "Polygon"
    upd = call(tools, "update_feature", {"feature_id": out["id"], "use_geo_input": True}, ctx(geo=fc(BIG)))["feature"]
    assert upd["area_ha"] > out["area_ha"]


def test_other_users_cannot_see_or_touch(tools):
    fid = call(tools, "create_feature", {"feature_type": "farm", "attributes_json": '{"owner_name": "A"}',
                                         "latitude": -16.6, "longitude": -49.2})["feature"]["id"]
    other = ctx("u2")
    assert "not found" in call(tools, "get_feature", {"feature_id": fid}, other)["error"]
    assert call(tools, "list_features", {}, other)["count"] == 0
    assert "error" in call(tools, "update_feature", {"feature_id": fid, "name": "x"}, other)
    assert "error" in call(tools, "delete_feature", {"feature_id": fid}, other)
    assert call(tools, "get_feature", {"feature_id": fid})["feature"]["id"] == fid


@pytest.mark.parametrize("args, fragment", [
    ({"feature_type": "farm", "attributes_json": "{oops", "latitude": -16.6, "longitude": -49.2}, "not valid JSON"),
    ({"feature_type": "farm", "attributes_json": "[1]", "latitude": -16.6, "longitude": -49.2}, "JSON object"),
    ({"feature_type": "farm", "attributes_json": '{"herd_size": "x", "owner_name": "A"}', "latitude": -16.6, "longitude": -49.2}, "herd_size must be int"),
    ({"feature_type": "cow", "latitude": -16.6, "longitude": -49.2}, "unknown feature type"),
    ({"feature_type": "farm", "attributes_json": '{"owner_name": "A"}'}, "send a geospatial file"),
    ({"feature_type": "farm", "attributes_json": '{"owner_name": "A"}', "latitude": -16.6}, "both latitude and longitude"),
    ({"feature_type": "farm", "attributes_json": '{"owner_name": "A"}', "latitude": 95.0, "longitude": 0.0}, "latitude must be a number between -90 and 90"),
    ({"feature_type": "farm", "attributes_json": '{"owner_name": "A"}', "latitude": -20.0, "longitude": -49.2}, "no source returned"),
])
def test_errors_come_back_as_json_never_raise(tools, args, fragment):
    assert fragment in call(tools, "create_feature", args)["error"]


def test_geo_input_without_polygon_is_an_error(tools):
    point = fc({"type": "Point", "coordinates": [-49.2, -16.6]})
    assert "no polygon" in call(tools, "create_feature", {"feature_type": "farm", "attributes_json": '{"owner_name": "A"}'}, ctx(geo=point))["error"]
    fid = call(tools, "create_feature", {"feature_type": "farm", "attributes_json": '{"owner_name": "A"}', "latitude": -16.6, "longitude": -49.2})["feature"]["id"]
    assert "error" in call(tools, "update_feature", {"feature_id": fid, "use_geo_input": True})  # no geo input at all


@pytest.mark.parametrize("user", [None, ""])
@pytest.mark.parametrize("name, args", [
    ("create_feature", {"feature_type": "farm", "attributes_json": '{"owner_name": "A"}', "latitude": -16.6, "longitude": -49.2}),
    ("get_feature", {"feature_id": "x"}),
    ("list_features", {}),
    ("update_feature", {"feature_id": "x", "name": "n"}),
    ("delete_feature", {"feature_id": "x"}),
])
def test_tools_fail_closed_without_user_id(tools, name, args, user):
    assert "user_id" in call(tools, name, args, ctx(user))["error"]


def test_tools_never_touch_ownerless_features_without_user_id(tools):
    manager_tools = tools
    fid = call(manager_tools, "create_feature", {"feature_type": "farm", "attributes_json": '{"owner_name": "A"}',
                                                  "latitude": -16.6, "longitude": -49.2})["feature"]["id"]
    assert "user_id" in call(manager_tools, "delete_feature", {"feature_id": fid}, ctx(None))["error"]
    assert call(manager_tools, "get_feature", {"feature_id": fid})["feature"]["id"] == fid


@pytest.mark.parametrize("lat, lon", [("abc", -49.2), (-16.6, "x"), ([1], 2)])
def test_wrong_argument_types_come_back_as_errors(tools, lat, lon):
    out = call(tools, "create_feature", {"feature_type": "farm", "attributes_json": '{"owner_name": "A"}',
                                         "latitude": lat, "longitude": lon})
    assert "error" in out


@pytest.mark.parametrize("name", ["create_feature", "update_feature"])
def test_non_string_attributes_json_is_a_clear_error(tools, name):
    fid = call(tools, "create_feature", {"feature_type": "farm", "attributes_json": '{"owner_name": "A"}',
                                         "latitude": -16.6, "longitude": -49.2})["feature"]["id"]
    args = {"feature_type": "farm", "latitude": -16.6, "longitude": -49.2} if name == "create_feature" else {"feature_id": fid}
    out = call(tools, name, {**args, "attributes_json": 5})
    assert out["error"] == "attributes_json must be a string containing a JSON object"


def test_attributes_json_size_limit(tools):
    big = json.dumps({"owner_name": "x" * 10_001})
    out = call(tools, "create_feature", {"feature_type": "farm", "attributes_json": big, "latitude": -16.6, "longitude": -49.2})
    assert "at most 10000 characters" in out["error"]


@pytest.mark.parametrize("name", ["get_feature", "update_feature", "delete_feature"])
@pytest.mark.parametrize("bad", [{"a": 1}, 5, ["x"]])
def test_non_string_feature_id_is_an_error_with_a_sql_store(tmp_path, name, bad):
    from sqlalchemy import create_engine
    from semente.features.store import SqlFeatureStore
    engine = create_engine(f"sqlite:///{tmp_path}/t.db")
    manager = FeatureManager(TYPES, SqlFeatureStore(engine))
    sql_tools = {t.name: t for t in feature_tools(manager)}
    assert "feature_id must be a string" in call(sql_tools, name, {"feature_id": bad})["error"]


def test_create_feature_source_param_restricts_the_lookup():
    calls = []

    def hook(key, geom):
        def f(lat, lon):
            calls.append(key)
            return geom
        return feature_source(key, register=False)(f)

    manager = FeatureManager(TYPES, InMemoryFeatureStore(), sources=lambda: [hook("a", SQUARE), hook("b", BIG)])
    t = {x.name: x for x in feature_tools(manager)}
    assert "source" in tool_schema(t["create_feature"])["parameters"]["properties"]
    assert "source" not in tool_schema(t["create_feature"])["parameters"]["required"]
    out = call(t, "create_feature", {"feature_type": "farm", "attributes_json": '{"owner_name": "Ana"}',
                                     "latitude": -16.6, "longitude": -49.2, "source": "b"})
    assert out["feature"]["source"] == "b" and calls == ["b"]
    bad = call(t, "create_feature", {"feature_type": "farm", "attributes_json": '{"owner_name": "Ana"}',
                                     "latitude": -16.6, "longitude": -49.2, "source": "ghost"})
    assert "unknown feature source" in bad["error"]


def test_create_feature_source_is_ignored_for_geo_input(tools):
    out = call(tools, "create_feature", {"feature_type": "farm", "attributes_json": '{"owner_name": "Ana"}',
                                         "source": "hook"}, ctx(geo=fc(SQUARE)))
    assert out["feature"]["source"] == "geo_input"


# ---- source allowlist at the tool boundary (the model must not reach non-enabled sources) -----------

def _app_tools(property_sources, whatsapp=None):
    """The CRUD tools exactly as build_agent wires them for a manifest."""
    from semente.agents.build_agent import _with_features
    from semente.backends.base import AgentSpec
    from semente.features import manager as manager_module
    from semente.manifest import Manifest

    feature_source("plots")(lambda lat, lon: SQUARE)
    feature_source("pinsrc")(lambda lat, lon: BIG)
    manifest = Manifest(name="t", property_sources=property_sources, whatsapp=whatsapp or {},
                        feature_types={"farm": {"attributes": {"owner_name": {"type": "str"}}}})
    spec = _with_features(AgentSpec(name="a", instructions=lambda c: "x", tools=[]), manifest)
    return {t.name: t for t in spec.tools}


CREATE = {"feature_type": "farm", "attributes_json": '{"owner_name": "Ana"}', "latitude": -16.605, "longitude": -49.265}


def test_tool_rejects_a_registered_source_that_is_not_enabled():
    tools = _app_tools(["plots"])
    out = call(tools, "create_feature", {**CREATE, "source": "buffer"})
    assert "error" in out and "buffer" in out["error"] and "plots" in out["error"]  # lists the allowed ones


def test_tool_accepts_an_enabled_source():
    out = call(_app_tools(["plots"]), "create_feature", {**CREATE, "source": "plots"})
    assert out["feature"]["source"] == "plots"


def test_tool_accepts_the_pin_source_even_if_not_enabled():
    tools = _app_tools(["plots"], whatsapp={"location_pin": {"source": "pinsrc", "feature_type": "farm"}})
    assert call(tools, "create_feature", {**CREATE, "source": "pinsrc"})["feature"]["source"] == "pinsrc"
    assert "error" in call(tools, "create_feature", {**CREATE, "source": "buffer"})


def test_tool_without_source_keeps_the_old_behavior():
    assert call(_app_tools(["plots"]), "create_feature", CREATE)["feature"]["source"] == "plots"
