"""Pasted-GeoJSON extraction tests (regex + balanced JSON validation)."""

import json

from semente.services.geospatial.geojson_io import (
    GEO_INPUT_PLACEHOLDER,
    extract_geojson_from_text,
    is_geojson_object,
    parse_geojson_object,
)


def _polygon_geojson() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]],
                },
            }
        ],
    }


def test_extract_single_geojson_replaces_it_with_placeholder():
    text = f"Registre: {json.dumps(_polygon_geojson())} por favor"
    cleaned, objects = extract_geojson_from_text(text)

    assert GEO_INPUT_PLACEHOLDER in cleaned
    assert "coordinates" not in cleaned
    assert "Registre:" in cleaned and "por favor" in cleaned
    assert len(objects) == 1 and is_geojson_object(objects[0])


def test_extract_fenced_geojson_removes_the_fence():
    text = "Veja:\n```json\n" + json.dumps(_polygon_geojson()) + "\n```\nFim"
    cleaned, objects = extract_geojson_from_text(text)

    assert "```" not in cleaned
    assert GEO_INPUT_PLACEHOLDER in cleaned
    assert len(objects) == 1


def test_extract_multiple_geojsons():
    text = (
        f"A: {json.dumps(_polygon_geojson())}\n"
        f"B: {json.dumps(_polygon_geojson())}"
    )
    cleaned, objects = extract_geojson_from_text(text)

    assert cleaned.count(GEO_INPUT_PLACEHOLDER) == 2
    assert len(objects) == 2


def test_two_geojsons_in_one_fence_become_one_placeholder():
    text = (
        "```json\n"
        + json.dumps(_polygon_geojson())
        + "\n"
        + json.dumps(_polygon_geojson())
        + "\n```"
    )
    cleaned, objects = extract_geojson_from_text(text)

    assert cleaned == GEO_INPUT_PLACEHOLDER
    assert len(objects) == 2


def test_invalid_json_is_left_untouched():
    text = 'Isto não é JSON: {"type": "FeatureCollection", "features": ['
    cleaned, objects = extract_geojson_from_text(text)

    assert cleaned == text
    assert objects == []


def test_ordinary_json_is_left_untouched():
    text = 'Config: {"type": "config", "value": 1}'
    cleaned, objects = extract_geojson_from_text(text)

    assert cleaned == text
    assert objects == []


def test_nested_geometry_is_not_extracted_twice():
    text = json.dumps(_polygon_geojson())
    cleaned, objects = extract_geojson_from_text(text)

    assert cleaned == GEO_INPUT_PLACEHOLDER
    assert len(objects) == 1


def test_extract_geojson_with_type_not_first_key():
    payload = _polygon_geojson()
    text = json.dumps({"crs": {"type": "name"}, **payload})
    cleaned, objects = extract_geojson_from_text(text)

    assert cleaned == GEO_INPUT_PLACEHOLDER
    assert len(objects) == 1
    assert objects[0]["type"] == "FeatureCollection"


def test_parse_geojson_object_accepts_bytes_and_str():
    raw = json.dumps(_polygon_geojson())
    assert parse_geojson_object(raw)["type"] == "FeatureCollection"
    assert parse_geojson_object(raw.encode())["type"] == "FeatureCollection"
