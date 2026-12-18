import json

import pytest

gpd = pytest.importorskip("geopandas")
from shapely.geometry import Point, Polygon  # noqa: E402

from semente.features.geo_files import (  # noqa: E402
    get_geo_file, list_geo_files, load_geo_files, register_geo_file, remove_geo_file,
)
from semente.manifest import Manifest  # noqa: E402
from semente.property_sources import get_source  # noqa: E402
from semente.services.geospatial.geojson_io import GeoFileError  # noqa: E402

# Two squares and a bow-tie near Goiania, authored in lon/lat then written in SIRGAS 2000 / UTM 22S.
SQ_A = Polygon([(-49.27, -16.61), (-49.26, -16.61), (-49.26, -16.60), (-49.27, -16.60)])
SQ_B = Polygon([(-49.25, -16.61), (-49.24, -16.61), (-49.24, -16.60), (-49.25, -16.60)])
BOWTIE = Polygon([(-49.23, -16.61), (-49.22, -16.60), (-49.22, -16.61), (-49.23, -16.60)])  # self-intersecting


def write(tmp_path, geoms, name="plots.geojson", crs=4326, **cols):
    gdf = gpd.GeoDataFrame(cols, geometry=geoms, crs=crs)
    if crs != 4326:
        gdf = gdf.to_crs(crs)
    path = tmp_path / name
    gdf.to_file(path, driver="GeoJSON")
    return path


@pytest.fixture
def utm_file(tmp_path):
    gdf = gpd.GeoDataFrame({"id": ["a", "b", "c"], "name": ["Alpha", "Beta", "Gamma"], "area_ref": [1.0, 2.0, 3.0]},
                           geometry=[SQ_A, SQ_B, BOWTIE], crs=4326).to_crs(31982)
    path = tmp_path / "plots_utm.geojson"
    gdf.to_file(path, driver="GeoJSON")
    return path


def test_point_inside_utm_file_returns_wgs84_candidate(utm_file):
    source = register_geo_file("plots", utm_file)
    (cand,) = source.find_by_point(-16.605, -49.265)
    assert cand.candidate_id == "plots:a" and cand.name == "Alpha" and cand.source == "plots"
    assert cand.attributes["area_ref"] == 1.0 and cand.distance_m == 0.0
    lon, lat = cand.geometry["coordinates"][0][0]
    assert -49.28 < lon < -49.25 and -16.62 < lat < -16.59  # reprojected back to lon/lat
    assert cand.area_ha == pytest.approx(118.5, rel=0.02)  # 1112 m x 1065 m (0.01 deg at lat -16.6)


def test_point_outside_every_polygon(utm_file):
    assert register_geo_file("plots", utm_file).find_by_point(0.0, 0.0) == []


def test_invalid_query_coordinate(utm_file):
    with pytest.raises(ValueError):
        register_geo_file("plots", utm_file).find_by_point(95, 0)


def test_find_by_id_and_unknown(utm_file):
    source = register_geo_file("plots", utm_file)
    assert source.find_by_id("b").name == "Beta" and source.find_by_id("plots:b").name == "Beta"
    assert source.find_by_id("zzz") is None


def test_bowtie_is_repaired(utm_file):
    source = register_geo_file("plots", utm_file)
    cand = source.find_by_id("c")
    assert cand is not None and cand.geometry["type"] in ("Polygon", "MultiPolygon")
    from semente.features.geometry import validate_geometry
    validate_geometry(cand.geometry)  # valid after repair


def test_ids_fall_back_to_positions_without_unique_id_column(tmp_path):
    path = write(tmp_path, [SQ_A, SQ_B], name="noid.geojson")
    source = register_geo_file("noid", path)
    assert source.find_by_id("0-1") is not None
    dup = write(tmp_path, [SQ_A, SQ_B], name="dup.geojson", id=["x", "x"])
    assert register_geo_file("dup", dup).find_by_id("0-0") is not None


def test_info_list_remove_unregisters_source(utm_file):
    register_geo_file("plots", utm_file)
    info = list_geo_files()
    assert info[0]["name"] == "plots" and info[0]["features"] == 3 and len(info[0]["bounds"]) == 4
    assert get_geo_file("plots").info() == info[0]
    assert get_source("plots") is get_geo_file("plots")
    remove_geo_file("plots")
    assert list_geo_files() == []
    with pytest.raises(KeyError):
        get_source("plots")
    with pytest.raises(KeyError):
        remove_geo_file("plots")
    with pytest.raises(KeyError):
        get_geo_file("plots")


def test_duplicate_and_reserved_names(utm_file):
    register_geo_file("plots", utm_file)
    with pytest.raises(ValueError, match="already registered"):
        register_geo_file("plots", utm_file)
    with pytest.raises(ValueError, match="already a registered source"):
        register_geo_file("buffer", utm_file)
    with pytest.raises(ValueError, match="must match"):
        register_geo_file("Bad Name", utm_file)
    assert [i["name"] for i in list_geo_files()] == ["plots"]


def test_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        register_geo_file("ghost", tmp_path / "nope.geojson")
    assert list_geo_files() == []


def test_corrupted_files(tmp_path):
    bad_json = tmp_path / "bad.geojson"
    bad_json.write_bytes(b"{not json")
    bad_zip = tmp_path / "bad.zip"
    bad_zip.write_bytes(bytes(range(256)) * 4)
    for path in (bad_json, bad_zip):
        with pytest.raises(GeoFileError, match=path.name):
            register_geo_file("broken", path)
    assert list_geo_files() == []


def test_unsupported_extension(tmp_path):
    path = tmp_path / "x.txt"
    path.write_text("hi")
    with pytest.raises(GeoFileError, match="unsupported"):
        register_geo_file("txt", path)


def test_file_without_polygons(tmp_path):
    path = write(tmp_path, [Point(-49.2, -16.6)], name="points.geojson")
    with pytest.raises(GeoFileError, match="no polygons"):
        register_geo_file("pts", path)


def test_load_geo_files_relative_to_manifest_and_idempotent(utm_file, tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "p.geojson").write_text(utm_file.read_text())
    manifest = Manifest(name="t", geo_files={"plots": "p.geojson"}, source_dir=tmp_path / "app")
    (first,) = load_geo_files(manifest)
    assert first.path == (tmp_path / "app" / "p.geojson").resolve()
    assert load_geo_files(manifest) == [first]
    bad = Manifest(name="t", geo_files={"gone": "missing.geojson"}, source_dir=tmp_path)
    with pytest.raises(FileNotFoundError):
        load_geo_files(bad)


def test_geojson_text_roundtrip_is_json_safe(utm_file):
    cand = register_geo_file("plots", utm_file).find_by_id("a")
    json.dumps(cand.model_dump(mode="json"))


def test_non_numeric_query_coordinates_are_a_clear_error(utm_file):
    source = register_geo_file("plots", utm_file)
    for bad in (("abc", 0), (0, None), (True, 0)):
        with pytest.raises(ValueError, match="must be numbers"):
            source.find_by_point(*bad)


def test_file_without_crs_and_projected_coordinates_is_rejected(tmp_path):
    path = tmp_path / "nocrs.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"id": "a"},
        "geometry": {"type": "Polygon", "coordinates": [[[500000, 7000000], [500100, 7000000], [500100, 7000100], [500000, 7000000]]]}}]}))
    with pytest.raises(GeoFileError, match="outside lon/lat range"):
        register_geo_file("nocrs", path)
    assert list_geo_files() == []


@pytest.mark.parametrize("radius", [0, -5, float("nan"), float("inf"), "far", None])
def test_invalid_search_radius_is_rejected_like_buffer_source(utm_file, radius):
    with pytest.raises(ValueError, match="search_radius_m"):
        register_geo_file("plots", utm_file).find_by_point(-16.605, -49.265, radius)


def test_returned_candidate_always_touches_the_queried_point(tmp_path):
    """The index and the returned geometry are the same repaired shape: no silent mismatch."""
    from shapely.geometry import Point as P, shape
    bowtie = Polygon([(0, 0), (1, 1), (1, 0), (0, 1)])
    valid = Polygon([(2, 0), (3, 0), (3, 1), (2, 1)])
    holed = Polygon([(4, 0), (6, 0), (6, 2), (4, 2)], [[(4.5, 0.5), (5.5, 0.5), (5.5, 1.5), (4.5, 1.5)]])
    source = register_geo_file("mix", write(tmp_path, [bowtie, valid, holed], name="mix.geojson", id=["b", "v", "h"]))
    grid = [(x / 10, y / 10) for x in range(-5, 70, 3) for y in range(-5, 25, 3)]
    hits = 0
    for lon, lat in grid:
        for cand in source.find_by_point(lat, lon):
            hits += 1
            assert shape(cand.geometry).distance(P(lon, lat)) == 0.0, (lon, lat, cand.candidate_id)
    assert hits > 20
    assert source.find_by_point(0.1, 0.3) == []        # wedge between the repaired triangles
    assert source.find_by_point(1.0, 5.0) == []        # inside the hole
    assert [c.candidate_id for c in source.find_by_point(0.5, 0.2)] == ["mix:b"]


def _multi(tmp_path, parts_list, ids):
    from shapely.geometry import MultiPolygon
    return write(tmp_path, [MultiPolygon(p) for p in parts_list], name="multi.geojson", id=ids)


def _sq(x0, y0, x1, y1):
    return Polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])


@pytest.mark.parametrize("parts, points, expected_area_deg2", [
    ([_sq(0, 0, 1, 1), _sq(1, 0, 2, 1)], [(0.5, 0.5), (1.5, 0.5)], 2.0),    # neighbours sharing an edge
    ([_sq(0, 0, 2, 2), _sq(1, 0, 3, 2)], [(0.5, 1.0), (2.5, 1.0)], 6.0),    # overlapping parts: union, no double count
])
def test_multi_part_records_become_a_valid_geometry(tmp_path, parts, points, expected_area_deg2):
    from shapely.geometry import Point as P, shape
    from semente.features.geometry import validate_geometry
    source = register_geo_file("m", _multi(tmp_path, [parts], ["r"]))
    for lon, lat in points:
        (cand,) = source.find_by_point(lat, lon)
        validate_geometry(cand.geometry)  # the manager would otherwise skip this source
        assert shape(cand.geometry).distance(P(lon, lat)) == 0.0
    from shapely.ops import unary_union
    returned = shape(source.find_by_id("r").geometry)
    assert returned.equals(unary_union(parts))
    assert returned.area == pytest.approx(expected_area_deg2)  # overlap counted once
