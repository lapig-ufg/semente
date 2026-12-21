import math

import pytest

from semente.features.geometry import (
    area_ha, bbox, geometry_from_geo_input, validate_geometry, vertex_count,
)
from semente.features.model import Feature, InvalidGeometryError

# ~1 km x ~1 km square near the equator-ish (lat -16.6): width scaled by cos(lat).
_LAT = -16.6
_DLAT = 1000 / 111_195.0
_DLON = _DLAT / math.cos(math.radians(_LAT))
RING = [[-49.26, _LAT], [-49.26 + _DLON, _LAT], [-49.26 + _DLON, _LAT + _DLAT], [-49.26, _LAT + _DLAT], [-49.26, _LAT]]
POLY = {"type": "Polygon", "coordinates": [RING]}


def test_valid_polygon_multipolygon_and_feature():
    assert validate_geometry(POLY) == POLY
    multi = {"type": "MultiPolygon", "coordinates": [[RING]]}
    assert validate_geometry(multi)["type"] == "MultiPolygon"
    assert validate_geometry({"type": "Feature", "properties": {}, "geometry": POLY}) == POLY


def test_z_is_dropped_and_crs84_accepted():
    geom = {"type": "Polygon", "coordinates": [[p + [10] for p in RING]],
            "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}}}
    assert validate_geometry(geom) == POLY


@pytest.mark.parametrize("geom, msg", [
    ({"type": "Point", "coordinates": [0, 0]}, "Polygon or MultiPolygon"),
    ({"type": "LineString", "coordinates": [[0, 0], [1, 1]]}, "Polygon or MultiPolygon"),
    ("nope", "GeoJSON object"),
    ({"type": "Polygon", "coordinates": []}, "at least one ring"),
    ({"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1]]]}, "closed"),
    ({"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [0, 0]]]}, "4 positions"),
    ({"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, "a"], [0, 0]]]}, "invalid position"),
    ({"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, float("nan")], [0, 0]]]}, "invalid position"),
    ({"type": "MultiPolygon", "coordinates": []}, "at least one polygon"),
])
def test_structural_errors(geom, msg):
    with pytest.raises(InvalidGeometryError, match=msg):
        validate_geometry(geom)


def test_utm_coordinates_rejected_with_hint():
    utm = {"type": "Polygon", "coordinates": [[[500000, 8160000], [500100, 8160000], [500100, 8160100], [500000, 8160000]]]}
    with pytest.raises(InvalidGeometryError, match="EPSG:4326"):
        validate_geometry(utm)


def test_declared_crs_other_than_4326_rejected():
    geom = {**POLY, "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::31982"}}}
    with pytest.raises(InvalidGeometryError, match="31982"):
        validate_geometry(geom)


def test_bowtie_rejected():
    pytest.importorskip("shapely")
    bowtie = {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]}
    with pytest.raises(InvalidGeometryError, match="invalid geometry"):
        validate_geometry(bowtie)


def test_area_of_one_km2_square():
    assert area_ha(POLY) == pytest.approx(100.0, rel=0.01)


def test_area_subtracts_holes():
    hole = [[-49.2595, -16.5995], [-49.2595, -16.5990], [-49.2590, -16.5990], [-49.2590, -16.5995], [-49.2595, -16.5995]]
    holed = {"type": "Polygon", "coordinates": [RING, hole]}
    assert area_ha(holed) < area_ha(POLY)


def test_bbox_and_vertices():
    assert bbox(POLY)[0] == -49.26 and bbox(POLY)[1] == _LAT
    assert vertex_count(POLY) == 5
    assert vertex_count({"type": "MultiPolygon", "coordinates": [[RING], [RING]]}) == 10


def test_from_geo_input_feature_collection():
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [0, 0]}},
        {"type": "Feature", "properties": {}, "geometry": POLY}]}
    assert geometry_from_geo_input(fc) == POLY


def test_from_geo_input_collection_of_multipolygons_is_flattened():
    other = [[x + 1, y] for x, y in RING]  # disjoint copy, 1 degree east
    gc = {"type": "GeometryCollection", "geometries": [
        {"type": "MultiPolygon", "coordinates": [[RING]]}, {"type": "MultiPolygon", "coordinates": [[other]]}]}
    out = geometry_from_geo_input({"type": "Feature", "properties": {}, "geometry": gc})
    assert out["type"] == "MultiPolygon" and len(out["coordinates"]) == 2


def test_from_geo_input_without_polygon():
    with pytest.raises(InvalidGeometryError, match="no polygon"):
        geometry_from_geo_input({"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [0, 0]}}]})


def test_feature_summary_is_compact():
    feature = Feature(id="a", type="farm", geometry=POLY, area_ha=1.0, created_at="t", updated_at="t")
    summary = feature.summary()
    assert summary["geometry_type"] == "Polygon" and summary["vertices"] == 5
    assert "coordinates" not in str(summary)
