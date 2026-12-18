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


def test_invalid_geometry_from_hook_is_source_error():
    point = {"type": "Point", "coordinates": [0, 0]}
    src = feature_source("h", register=False)(lambda lat, lon: point)
    with pytest.raises(PropertySourceError, match="invalid geometry") as exc:
        src.find_by_point(0, 0)
    assert exc.value.kind == "unavailable"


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
