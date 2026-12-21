import threading

import pytest

from semente.features import geo_files as geo_files_module
from semente.features import manager as manager_module
from semente.features.geometry import area_ha
from semente.features.manager import FeatureManager, configure, get_manager
from semente.features.model import (
    DuplicateFeatureError, FeatureNotFoundError, FeatureValidationError, InvalidGeometryError,
    RoiNotFoundError, parse_feature_types,
)
from semente.features.sources import feature_source
from semente.features.store import InMemoryFeatureStore
from semente.manifest import Manifest
from semente.property_sources import PropertySourceError

SQUARE = {"type": "Polygon", "coordinates": [[[-49.27, -16.61], [-49.26, -16.61], [-49.26, -16.60], [-49.27, -16.60], [-49.27, -16.61]]]}
OTHER = {"type": "Polygon", "coordinates": [[[-49.25, -16.61], [-49.24, -16.61], [-49.24, -16.60], [-49.25, -16.60], [-49.25, -16.61]]]}
TYPES = parse_feature_types({"farm": {
    "description": "A rural property",
    "attributes": {"owner_name": {"type": "str", "required": True}, "herd_size": {"type": "int", "default": 0},
                   "crop": {"type": "str", "choices": ["soy", "corn"]}}}})


def src(key, result=None, error=None):
    def hook(lat, lon):
        if error:
            raise error
        return result
    return feature_source(key, register=False)(hook)


def make(*sources):
    return FeatureManager(TYPES, InMemoryFeatureStore(), sources=lambda: list(sources))


def test_full_crud_cycle():
    m = make()
    created = m.create("farm", owner_id="u1", name="Alpha", attributes={"owner_name": "Ana"}, geometry=SQUARE)
    assert created.attributes == {"owner_name": "Ana", "herd_size": 0}
    assert created.source == "manual" and created.area_ha > 0 and created.created_at == created.updated_at
    assert m.get(created.id, "u1") == created and m.list(owner_id="u1") == [created]
    updated = m.update(created.id, owner_id="u1", name="Beta", attributes={"herd_size": 5, "crop": "soy"})
    assert (updated.name, updated.attributes["herd_size"], updated.attributes["crop"]) == ("Beta", 5, "soy")
    assert updated.attributes["owner_name"] == "Ana" and updated.created_at == created.created_at
    m.delete(created.id, "u1")
    assert m.get(created.id) is None and m.list() == []


def test_create_by_point_uses_first_source_with_results():
    empty, hit, never = src("a"), src("b", {"type": "Feature", "id": "P1", "properties": {"name": "Plot 1"}, "geometry": SQUARE}), src("c", OTHER)
    f = make(empty, hit, never).create("farm", attributes={"owner_name": "Ana"}, latitude=-16.605, longitude=-49.265)
    assert (f.source, f.source_id, f.name, f.geometry) == ("b", "P1", "Plot 1", SQUARE)
    assert f.area_ha > 0


def test_explicit_name_wins_over_source_name():
    hit = src("b", {"type": "Feature", "properties": {"name": "Plot 1"}, "geometry": SQUARE})
    f = make(hit).create("farm", name="Mine", attributes={"owner_name": "Ana"}, latitude=-16.6, longitude=-49.2)
    assert f.name == "Mine"


def test_failing_source_falls_through_and_all_failing_raises():
    bad = src("bad", error=PropertySourceError("timeout", "slow"))
    f = make(bad, src("ok", SQUARE)).create("farm", attributes={"owner_name": "A"}, latitude=-16.6, longitude=-49.2)
    assert f.source == "ok"
    with pytest.raises(PropertySourceError, match="slow"):
        make(bad).create("farm", attributes={"owner_name": "A"}, latitude=-16.6, longitude=-49.2)


def test_no_source_finds_roi():
    with pytest.raises(RoiNotFoundError):
        make(src("a")).create("farm", attributes={"owner_name": "A"}, latitude=-16.6, longitude=-49.2)


@pytest.mark.parametrize("lat, lon, msg", [
    (95, 0, "latitude must be a number between -90 and 90, got 95"),
    (0, 181, "longitude must be a number between -180 and 180"),
    ("abc", 0, "latitude must be a number"),
    (float("nan"), 0, "latitude must be a number"),
])
def test_invalid_coordinate_is_a_clear_validation_error(lat, lon, msg):
    with pytest.raises(FeatureValidationError, match=msg):
        make(src("a", SQUARE)).create("farm", attributes={"owner_name": "A"}, latitude=lat, longitude=lon)


class _RawSource:
    """A plain PR #7 PropertySource (no decorator) returning whatever geometry it is given."""

    def __init__(self, key, geometry):
        self.key, self.geometry = key, geometry

    def find_by_point(self, latitude, longitude, search_radius_m=2000):
        from semente.property_sources import GeometryOrigin, PropertyCandidate
        return [PropertyCandidate(candidate_id=f"{self.key}-1", origin=GeometryOrigin.REGISTERED_BOUNDARY,
                                  source=self.key, geometry=self.geometry, area_ha=0.0)]

    def find_by_id(self, identifier):
        return None


BOWTIE = {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]}
POINT = {"type": "Point", "coordinates": [0, 0]}


@pytest.mark.parametrize("bad", [BOWTIE, POINT])
def test_raw_source_with_invalid_geometry_is_never_persisted(bad):
    pytest.importorskip("shapely")
    attrs = {"owner_name": "A"}
    m = make(_RawSource("raw", bad))
    with pytest.raises(RoiNotFoundError):
        m.create("farm", attributes=attrs, latitude=-16.6, longitude=-49.2)
    assert m.list() == []
    fallback = make(_RawSource("raw", bad), _RawSource("good", SQUARE)).create("farm", attributes=attrs, latitude=-16.6, longitude=-49.2)
    assert fallback.source == "good" and fallback.area_ha > 0  # area recomputed from the validated geometry
    assert [f.id for f in m.list()] == [] and len(make(_RawSource("raw", bad)).list()) == 0


def test_source_rejecting_the_coordinate_is_skipped():
    from semente.property_sources import BufferSource
    f = make(BufferSource(), src("ok", SQUARE)).create("farm", attributes={"owner_name": "A"}, latitude=88, longitude=0)
    assert f.source == "ok"


def test_name_and_string_attribute_limits():
    from semente.features.model import MAX_NAME_LENGTH, MAX_STR_ATTRIBUTE_LENGTH
    m = make()
    with pytest.raises(FeatureValidationError, match="name must be a string of at most 200"):
        m.create("farm", name="x" * (MAX_NAME_LENGTH + 1), attributes={"owner_name": "A"}, geometry=SQUARE)
    with pytest.raises(FeatureValidationError, match="owner_name must be at most 1000 characters"):
        m.create("farm", attributes={"owner_name": "x" * (MAX_STR_ATTRIBUTE_LENGTH + 1)}, geometry=SQUARE)
    f = m.create("farm", name="x" * MAX_NAME_LENGTH, attributes={"owner_name": "x" * MAX_STR_ATTRIBUTE_LENGTH}, geometry=SQUARE)
    with pytest.raises(FeatureValidationError, match="name must be"):
        m.update(f.id, name="y" * (MAX_NAME_LENGTH + 1))


def test_long_source_name_is_truncated_not_fatal():
    hit = src("h", {"type": "Feature", "properties": {"name": "n" * 500}, "geometry": SQUARE})
    assert len(make(hit).create("farm", attributes={"owner_name": "A"}, latitude=-16.6, longitude=-49.2).name) == 200


@pytest.mark.parametrize("kwargs", [
    {}, {"geometry": SQUARE, "latitude": -16.6, "longitude": -49.2}, {"latitude": -16.6}, {"longitude": -49.2},
])
def test_exactly_one_location_input(kwargs):
    with pytest.raises(FeatureValidationError, match="either a geometry or both"):
        make(src("a", SQUARE)).create("farm", attributes={"owner_name": "A"}, **kwargs)


def test_unknown_type_lists_known():
    with pytest.raises(FeatureValidationError, match=r"unknown feature type 'cow' \(known: farm\)"):
        make().create("cow", geometry=SQUARE)


def test_invalid_attributes_and_geometry_do_not_store_or_query_sources():
    called = []
    m = make(feature_source("s", register=False)(lambda a, b: called.append(1)))
    with pytest.raises(FeatureValidationError, match="owner_name is required"):
        m.create("farm", latitude=-16.6, longitude=-49.2)
    assert not called
    with pytest.raises(FeatureValidationError, match="herd_size must be int"):
        m.create("farm", attributes={"owner_name": "A", "herd_size": "many"}, geometry=SQUARE)
    with pytest.raises(InvalidGeometryError):
        m.create("farm", attributes={"owner_name": "A"}, geometry={"type": "Point", "coordinates": [0, 0]})
    bowtie = {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]}
    with pytest.raises(InvalidGeometryError):
        m.create("farm", attributes={"owner_name": "A"}, geometry=bowtie)
    assert m.list() == []


def test_duplicate_and_bad_id():
    m = make()
    m.create("farm", id="x", attributes={"owner_name": "A"}, geometry=SQUARE)
    with pytest.raises(DuplicateFeatureError):
        m.create("farm", id="x", attributes={"owner_name": "B"}, geometry=OTHER)
    for bad in ("", "y" * 65):
        with pytest.raises(FeatureValidationError, match="id must be"):
            m.create("farm", id=bad, attributes={"owner_name": "A"}, geometry=SQUARE)


def test_owner_scoping():
    m = make()
    f = m.create("farm", owner_id="u1", attributes={"owner_name": "A"}, geometry=SQUARE)
    m.create("farm", owner_id="u2", attributes={"owner_name": "B"}, geometry=OTHER)
    assert m.get(f.id, "u2") is None and m.get(f.id) is not None
    assert [x.id for x in m.list(owner_id="u1")] == [f.id] and len(m.list()) == 2
    with pytest.raises(FeatureNotFoundError):
        m.update(f.id, owner_id="u2", name="hack")
    with pytest.raises(FeatureNotFoundError):
        m.delete(f.id, owner_id="u2")
    assert m.get(f.id, "u1").name is None


def test_update_merge_none_deletes_and_revalidates():
    m = make()
    f = m.create("farm", attributes={"owner_name": "A", "crop": "soy"}, geometry=SQUARE)
    assert "crop" not in m.update(f.id, attributes={"crop": None}).attributes
    with pytest.raises(FeatureValidationError, match="crop must be one of"):
        m.update(f.id, attributes={"crop": "rice"})
    with pytest.raises(FeatureValidationError, match="owner_name is required"):
        m.update(f.id, attributes={"owner_name": None})
    with pytest.raises(FeatureValidationError, match="unknown attribute"):
        m.update(f.id, attributes={"color": "red"})
    assert m.get(f.id).attributes["owner_name"] == "A"  # failed updates stored nothing


def test_update_geometry_recomputes_area_and_bumps_timestamp(monkeypatch):
    m = make()
    f = m.create("farm", attributes={"owner_name": "A"}, geometry=SQUARE)
    monkeypatch.setattr(manager_module, "_now", lambda: "2099-01-01T00:00:00Z")
    big = {"type": "Polygon", "coordinates": [[[-49.3, -16.7], [-49.1, -16.7], [-49.1, -16.5], [-49.3, -16.5], [-49.3, -16.7]]]}
    u = m.update(f.id, geometry=big)
    assert u.area_ha > f.area_ha and u.updated_at == "2099-01-01T00:00:00Z" and u.created_at == f.created_at
    with pytest.raises(InvalidGeometryError):
        m.update(f.id, geometry={"type": "Point", "coordinates": [0, 0]})


def test_delete_nonexistent():
    with pytest.raises(FeatureNotFoundError):
        make().delete("ghost")
    m = make()
    f = m.create("farm", attributes={"owner_name": "A"}, geometry=SQUARE)
    m.delete(f.id)
    with pytest.raises(FeatureNotFoundError):
        m.delete(f.id)


def test_concurrent_updates_of_one_feature_lose_nothing():
    m = make()
    f = m.create("farm", attributes={"owner_name": "A"}, geometry=SQUARE)
    results = []

    def bump(i):
        results.append(m.update(f.id, name=f"n{i}", attributes={"herd_size": i}))

    threads = [threading.Thread(target=bump, args=(i,)) for i in range(1, 11)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == 10 and m.get(f.id).attributes["herd_size"] in range(1, 11)


def test_describe_lists_types_attributes_and_sources():
    text = make(src("plots"), src("buffer")).describe()
    assert text.startswith("<feature_types>") and text.endswith("</feature_types>")
    assert "create_feature, get_feature, list_features, update_feature and delete_feature" in text
    assert "- farm: A rural property. Attributes: owner_name: str, required; herd_size: int, default 0; " \
           "crop: str, one of soy|corn." in text
    assert "Sources (priority order): plots, buffer." in text
    assert FeatureManager({}, InMemoryFeatureStore()).describe() == ""


def test_configure_and_get_manager(tmp_path):
    with pytest.raises(RuntimeError, match="features not configured"):
        get_manager()
    assert configure(Manifest(name="t")) is None
    manifest = Manifest(name="t", feature_types={"farm": {"attributes": {"owner_name": {"type": "str", "required": True}}}})
    m = configure(manifest)
    assert get_manager() is m and "farm" in m.types
    assert isinstance(m.store, InMemoryFeatureStore)  # _default_store patched by the fixture
    assert configure(Manifest(name="t")) is None
    with pytest.raises(RuntimeError):
        get_manager()


def test_geo_file_end_to_end_through_manifest(tmp_path, caplog):
    gpd = pytest.importorskip("geopandas")
    from shapely.geometry import Polygon

    gdf = gpd.GeoDataFrame({"id": ["a"], "name": ["Alpha"]}, geometry=[Polygon(SQUARE["coordinates"][0])], crs=4326).to_crs(31982)
    gdf.to_file(tmp_path / "plots.geojson", driver="GeoJSON")
    (tmp_path / "semente.yaml").write_text(
        "name: t\nproperty_sources: [plots, buffer]\ngeo_files:\n  plots: plots.geojson\n"
        "feature_types:\n  farm:\n    attributes:\n      owner_name: {type: str, required: true}\n", encoding="utf-8")
    m = configure(Manifest.load(tmp_path / "semente.yaml"))
    assert "Sources (priority order): plots (geo file, 1 polygon), buffer." in m.describe()
    f = m.create("farm", attributes={"owner_name": "Ana"}, latitude=-16.605, longitude=-49.265)
    assert (f.source, f.name, f.source_id) == ("plots", "Alpha", "plots:a")
    outside = m.create("farm", attributes={"owner_name": "Ana"}, latitude=-10.0, longitude=-50.0)
    assert outside.source == "buffer"  # fell through the geo file to the next source


def test_geo_file_not_in_property_sources_warns(tmp_path, monkeypatch):
    gpd = pytest.importorskip("geopandas")
    from shapely.geometry import Polygon

    gpd.GeoDataFrame({"id": ["a"]}, geometry=[Polygon(SQUARE["coordinates"][0])], crs=4326).to_file(tmp_path / "p.geojson", driver="GeoJSON")
    warnings = []
    monkeypatch.setattr(geo_files_module, "log_warning", warnings.append)
    configure(Manifest(name="t", geo_files={"plots": "p.geojson"}, source_dir=tmp_path,
                       feature_types={"farm": {}}))
    assert any("plots" in w and "not in property_sources" in w for w in warnings)


def test_decorator_source_with_invalid_geometry_does_not_block_the_chain():
    bowtie = {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]}
    attrs = {"owner_name": "A"}
    with pytest.raises(RoiNotFoundError):
        make(src("bad", bowtie), src("none")).create("farm", attributes=attrs, latitude=-16.6, longitude=-49.2)
    assert make(src("bad", bowtie), src("good", SQUARE)).create("farm", attributes=attrs, latitude=-16.6, longitude=-49.2).source == "good"


def test_failing_hook_with_no_other_result_still_raises_the_source_error():
    """Availability failures keep the documented semantics: re-raised when no source found anything."""
    down = src("down", error=PropertySourceError("unavailable", "registry down"))
    with pytest.raises(PropertySourceError, match="registry down"):
        make(down, src("none")).create("farm", attributes={"owner_name": "A"}, latitude=-16.6, longitude=-49.2)


@pytest.mark.parametrize("kwargs, msg", [
    ({"attributes": [1]}, "attributes must be a mapping, got list"),
    ({"attributes": "x"}, "attributes must be a mapping"),
    ({"owner_id": 5, "attributes": {"owner_name": "A"}}, "owner_id must be a string or None, got int"),
])
def test_wrong_container_types_are_validation_errors(kwargs, msg):
    with pytest.raises(FeatureValidationError, match=msg):
        make().create("farm", geometry=SQUARE, **kwargs)
    f = make().create("farm", geometry=SQUARE, attributes={"owner_name": "A"})
    with pytest.raises(FeatureValidationError, match="owner_id must be"):
        make().update(f.id, owner_id=5)


def test_describe_pluralizes_polygons(tmp_path):
    gpd = pytest.importorskip("geopandas")
    from shapely.geometry import Polygon
    from semente.features.geo_files import register_geo_file
    gpd.GeoDataFrame({"id": ["a", "b"]}, geometry=[Polygon(SQUARE["coordinates"][0]), Polygon(OTHER["coordinates"][0])], crs=4326).to_file(tmp_path / "two.geojson", driver="GeoJSON")
    gpd.GeoDataFrame({"id": ["a"]}, geometry=[Polygon(SQUARE["coordinates"][0])], crs=4326).to_file(tmp_path / "one.geojson", driver="GeoJSON")
    two, one = register_geo_file("two", tmp_path / "two.geojson"), register_geo_file("one", tmp_path / "one.geojson")
    text = make(two, one).describe()
    assert "two (geo file, 2 polygons), one (geo file, 1 polygon)" in text


@pytest.mark.parametrize("parts", [
    [[(0.0, 0.0), (0.01, 0.0), (0.01, 0.01), (0.0, 0.01)], [(0.01, 0.0), (0.02, 0.0), (0.02, 0.01), (0.01, 0.01)]],   # shared edge
    [[(0.0, 0.0), (0.02, 0.0), (0.02, 0.02), (0.0, 0.02)], [(0.01, 0.0), (0.03, 0.0), (0.03, 0.02), (0.01, 0.02)]],   # overlap
])
def test_neighbouring_or_overlapping_parts_are_created_from_the_geo_file_not_the_next_source(tmp_path, parts):
    gpd = pytest.importorskip("geopandas")
    from shapely.geometry import MultiPolygon, Point, Polygon, shape
    from semente.features.geo_files import register_geo_file
    from semente.property_sources import BufferSource
    polys = [Polygon(p) for p in parts]
    gpd.GeoDataFrame({"id": ["r"]}, geometry=[MultiPolygon(polys)], crs=4326).to_file(tmp_path / "m.geojson", driver="GeoJSON")
    source = register_geo_file("m", tmp_path / "m.geojson")
    m = make(source, BufferSource())
    for part in polys:
        c = part.representative_point()
        f = m.create("farm", attributes={"owner_name": "A"}, latitude=c.y, longitude=c.x)
        assert f.source == "m" and f.area_ha > 0 and shape(f.geometry).distance(Point(c.x, c.y)) == 0.0
    first = polys[0].representative_point()
    union_ha = m.create("farm", attributes={"owner_name": "A"}, latitude=first.y, longitude=first.x).area_ha
    parts_ha = sum(area_ha({"type": "Polygon", "coordinates": [[list(c) for c in p.exterior.coords]]}) for p in polys)
    assert union_ha <= parts_ha + 0.01
    if polys[0].intersects(polys[1]) and polys[0].intersection(polys[1]).area > 0:
        assert union_ha < parts_ha  # overlap is counted once


def test_skipping_an_invalid_candidate_warns_with_source_and_reason(monkeypatch):
    warnings = []
    monkeypatch.setattr(manager_module, "log_warning", warnings.append)
    bowtie = {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]}
    pytest.importorskip("shapely")
    with pytest.raises(RoiNotFoundError):
        make(_RawSource("rawsrc", bowtie)).create("farm", attributes={"owner_name": "A"}, latitude=-16.6, longitude=-49.2)
    assert any("rawsrc" in w and "invalid geometry" in w and "Self-intersection" in w for w in warnings)


def test_update_with_non_mapping_attributes_is_a_validation_error():
    m = make()
    f = m.create("farm", attributes={"owner_name": "A"}, geometry=SQUARE)
    for bad in ([1], "x", 5):
        with pytest.raises(FeatureValidationError, match="attributes must be a mapping"):
            m.update(f.id, attributes=bad)
    assert m.get(f.id).attributes["owner_name"] == "A"


def test_create_by_point_with_source_queries_only_that_source():
    calls = []

    def tracked(key, result):
        def hook(lat, lon):
            calls.append(key)
            return result
        return feature_source(key, register=False)(hook)

    a, b = tracked("a", SQUARE), tracked("b", OTHER)
    f = make(a, b).create("farm", attributes={"owner_name": "Ana"}, latitude=-16.6, longitude=-49.2, source="b")
    assert calls == ["b"] and f.source == "b" and f.geometry == OTHER
    calls.clear()
    make(a, b).create("farm", attributes={"owner_name": "Ana"}, latitude=-16.6, longitude=-49.2)
    assert calls == ["a"]  # without source: priority order, first hit wins (unchanged)


def test_source_restriction_does_not_fall_through_to_other_sources():
    a, b = src("a", SQUARE), src("b", None)
    with pytest.raises(RoiNotFoundError):
        make(a, b).create("farm", attributes={"owner_name": "Ana"}, latitude=-16.6, longitude=-49.2, source="b")


def test_python_api_queries_any_registered_source_even_if_not_enabled(monkeypatch):
    # The manager is code-level API: the allowlist for the model lives in the create_feature tool.
    from semente.property_sources import register_source

    hook = feature_source("extra", register=False)(lambda lat, lon: OTHER)
    register_source("extra", lambda: hook)
    f = make(src("a", SQUARE)).create("farm", attributes={"owner_name": "Ana"}, latitude=-16.6,
                                      longitude=-49.2, source="extra")
    assert f.source == "extra" and f.geometry == OTHER


def test_unknown_source_for_point_is_validation_error():
    with pytest.raises(FeatureValidationError, match=r"unknown feature source 'ghost'.*registered"):
        make(src("a", SQUARE)).create("farm", attributes={"owner_name": "Ana"}, latitude=-16.6,
                                      longitude=-49.2, source="ghost")


def test_geometry_path_keeps_source_label():
    f = make().create("farm", attributes={"owner_name": "Ana"}, geometry=SQUARE, source="geo_input")
    assert f.source == "geo_input"
    assert make().create("farm", attributes={"owner_name": "Ana"}, geometry=SQUARE).source == "manual"
