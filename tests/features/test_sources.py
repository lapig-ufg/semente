import pytest

from semente.features.sources import FeatureSource, feature_source
from semente.manifest import Manifest
from semente.property_sources import (
    GeometryOrigin, PropertyCandidate, PropertySource, PropertySourceError, enabled_sources,
    get_source, registry, unregister_source,
)

POLY = {"type": "Polygon", "coordinates": [[[-49.26, -16.6], [-49.25, -16.6], [-49.25, -16.59], [-49.26, -16.6]]]}


def test_returns_registered_property_source():
    @feature_source("hook")
    def hook(latitude, longitude):
        return POLY

    assert isinstance(hook, PropertySource) and FeatureSource is PropertySource
    assert get_source("hook") is hook and hook.key == "hook"
    manifest = Manifest(name="t", property_sources=["hook"])
    assert enabled_sources(manifest) == [hook]


def test_register_false_does_not_register():
    feature_source("quiet", register=False)(lambda lat, lon: None)
    with pytest.raises(KeyError):
        get_source("quiet")


def test_geometry_dict_becomes_candidate():
    src = feature_source("h", register=False)(lambda lat, lon: POLY)
    (cand,) = src.find_by_point(-16.595, -49.255)
    assert cand.geometry == POLY and cand.source == "h" and cand.area_ha > 0
    assert cand.candidate_id == "h--16.59500--49.25500" and cand.distance_m == 0.0
    assert cand.origin is GeometryOrigin.REGISTERED_BOUNDARY


def test_feature_dict_uses_id_name_and_properties():
    feat = {"type": "Feature", "id": "F1", "properties": {"nome": "Fazenda X", "k": 1}, "geometry": POLY}
    src = feature_source("h", origin=GeometryOrigin.OSM_LANDUSE, register=False)(lambda lat, lon: feat)
    (cand,) = src.find_by_point(0, 0)
    assert (cand.candidate_id, cand.name, cand.attributes, cand.origin) == (
        "F1", "Fazenda X", {"nome": "Fazenda X", "k": 1}, GeometryOrigin.OSM_LANDUSE)


def test_candidate_and_list_pass_through_and_none_is_empty():
    cand = PropertyCandidate(candidate_id="c", origin=GeometryOrigin.USER_POLYGON, source="h", geometry=POLY, area_ha=1)
    assert feature_source("a", register=False)(lambda lat, lon: cand).find_by_point(0, 0) == [cand]
    assert feature_source("b", register=False)(lambda lat, lon: [cand, cand]).find_by_point(0, 0) == [cand, cand]
    assert feature_source("c", register=False)(lambda lat, lon: None).find_by_point(0, 0) == []
    assert feature_source("d", register=False)(lambda lat, lon: []).find_by_point(0, 0) == []


def test_invalid_geometry_from_hook_is_no_result_with_a_warning(monkeypatch):
    from semente.features import sources as sources_module
    warnings = []
    monkeypatch.setattr(sources_module, "log_warning", warnings.append)
    point = {"type": "Point", "coordinates": [0, 0]}
    assert feature_source("h", register=False)(lambda lat, lon: point).find_by_point(0, 0) == []
    assert feature_source("g", register=False)(lambda lat, lon: [point, POLY]).find_by_point(0, 0)[0].geometry == POLY
    assert len(warnings) == 2 and "invalid geometry" in warnings[0]


def test_hook_returning_garbage_is_a_source_error():
    with pytest.raises(PropertySourceError, match="must return"):
        feature_source("h", register=False)(lambda lat, lon: "nope").find_by_point(0, 0)


def test_hook_exceptions_are_wrapped_but_source_errors_pass():
    def boom(lat, lon):
        raise RuntimeError("db down")

    def slow(lat, lon):
        raise PropertySourceError("timeout", "too slow")

    with pytest.raises(PropertySourceError, match="db down") as exc:
        feature_source("a", register=False)(boom).find_by_point(0, 0)
    assert exc.value.kind == "unavailable"
    with pytest.raises(PropertySourceError) as exc:
        feature_source("b", register=False)(slow).find_by_point(0, 0)
    assert exc.value.kind == "timeout"


@pytest.mark.parametrize("lat, lon", [(91, 0), (0, 181), (float("nan"), 0), (0, float("inf")), ("a", 0)])
def test_invalid_coordinates_never_reach_the_hook(lat, lon):
    called = []
    src = feature_source("h", register=False)(lambda a, b: called.append(1))
    with pytest.raises(ValueError, match="Invalid coordinate"):
        src.find_by_point(lat, lon)
    assert not called


def test_find_by_id_is_none():
    assert feature_source("h", register=False)(lambda a, b: None).find_by_id("x") is None


def test_unregister_source():
    registry.register_source("tmp", lambda: feature_source("tmp", register=False)(lambda a, b: None))
    get_source("tmp")
    unregister_source("tmp")
    with pytest.raises(KeyError):
        get_source("tmp")
    with pytest.raises(KeyError):
        unregister_source("tmp")


def test_decorator_without_parentheses_is_a_clear_error():
    with pytest.raises(TypeError, match=r"use @feature_source\('key'\)"):
        @feature_source
        def hook(latitude, longitude):
            return None


@pytest.mark.parametrize("key", ["Bad Key", "1abc", "", "my-registry", None, 5])
def test_invalid_key(key):
    with pytest.raises(ValueError, match="must match"):
        feature_source(key)


def test_hook_arity_and_async_are_checked_at_decoration():
    with pytest.raises(TypeError, match="must accept"):
        feature_source("a", register=False)(lambda only_one: None)
    with pytest.raises(TypeError, match="must accept"):
        feature_source("a", register=False)(lambda a, b, c: None)

    async def hook(latitude, longitude):
        return None

    with pytest.raises(TypeError, match="async"):
        feature_source("a", register=False)(hook)
    with pytest.raises(TypeError, match="must accept"):  # called positionally: keyword-only hooks are rejected
        feature_source("a", register=False)(lambda *, latitude, longitude: None)
    assert feature_source("ok", register=False)(lambda lat, lon, extra=1: None).key == "ok"


@pytest.mark.parametrize("radius", [0, -1, float("nan"), float("inf"), "x", True])
def test_invalid_search_radius(radius):
    with pytest.raises(ValueError, match="search_radius_m"):
        feature_source("h", register=False)(lambda a, b: None).find_by_point(0, 0, radius)
