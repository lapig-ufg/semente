"""
Tests for the Harness input pre-processing geospatial-file handling
(Semente-native Input/GeoInput types, hermetic — no engine, no credentials).

    .venv/bin/python -m pytest tests/agent/test_input_preprocessing_geo.py -v
"""
import json
import os
import tempfile
import zipfile

import geopandas as gpd
from shapely.geometry import Polygon

from semente.core.harness import Harness
from semente.manifest import Manifest
from semente.tools.types import File, GeoInput, Input


def _agent() -> Harness:
    return Harness(
        agent=object(),
        welcoming_agent=object(),
        manifest=Manifest(name="test-app"),
    )


def _zipped_shapefile_bytes() -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        gdf = gpd.GeoDataFrame(
            {"name": ["p1"]},
            geometry=[Polygon([(0, 0), (0, 1), (1, 1), (1, 0)])],
            crs="EPSG:4326",
        )
        gdf.to_file(os.path.join(tmp, "layer.shp"))

        zip_path = os.path.join(tmp, "shape.zip")
        with zipfile.ZipFile(zip_path, "w") as archive:
            for name in os.listdir(tmp):
                if name.endswith((".shp", ".shx", ".dbf", ".prj", ".cpg")):
                    archive.write(os.path.join(tmp, name), name)

        return open(zip_path, "rb").read()


def test_geo_file_builds_geo_input_and_marker():
    user_text, run_input = _agent()._input_preprocessing(
        input="I want to register my property",
        images=None,
        audio=None,
        files=[File(content=_zipped_shapefile_bytes(), name="shape.zip")],
    )

    assert isinstance(run_input, Input)
    assert run_input.geo is not None
    geo = run_input.geo
    assert isinstance(geo, GeoInput)
    assert geo.id == "shape"
    assert geo.filename == "shape.zip"
    assert geo.geojson["type"] == "FeatureCollection"
    assert '<geo_input id="shape"/>' in user_text
    assert run_input.files == []
    # The raw document must not be carried over as a regular file.
    assert all(file.format != "zip" for file in run_input.files)


def test_invalid_geo_file_appends_error_note_and_no_geo():
    user_text, run_input = _agent()._input_preprocessing(
        input="Here is the file",
        images=None,
        audio=None,
        files=[File(content=b"not a geo file", name="shape.zip")],
    )

    assert run_input.geo is None
    assert "[GEOSPATIAL FILE]" in user_text


def test_non_geo_file_is_kept_in_input_files():
    document = File(content=b"%PDF-1.4 ...", name="document.pdf")
    user_text, run_input = _agent()._input_preprocessing(
        input="Hello",
        images=None,
        audio=None,
        files=[document],
    )

    assert run_input.geo is None
    assert user_text == "Hello"
    assert run_input.files == [document]


def test_zip_without_filename_is_detected_by_magic_bytes():
    user_text, run_input = _agent()._input_preprocessing(
        input="",
        images=None,
        audio=None,
        files=[File(content=_zipped_shapefile_bytes())],
    )

    assert run_input.geo is not None
    assert run_input.geo.id == "upload"
    assert '<geo_input id="upload"/>' in user_text


def test_text_passes_through_untouched():
    user_text, run_input = _agent()._input_preprocessing(
        input="Hello, how are you?",
        images=None,
        audio=None,
        files=None,
    )

    assert user_text == "Hello, how are you?"
    assert run_input.geo is None
    assert run_input.files == []


def test_shp_outside_archive_returns_user_facing_error():
    user_text, run_input = _agent()._input_preprocessing(
        input="Here is the shapefile",
        images=None,
        audio=None,
        files=[File(content=b"not a shapefile", name="layer.shp")],
    )

    assert run_input.geo is None
    assert "[GEOSPATIAL FILE]" in user_text
    assert ".zip" in user_text or ".rar" in user_text


def test_pasted_geojson_is_removed_and_replaced_by_marker():
    geojson = {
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
    text = f"Register this area: {json.dumps(geojson)}"
    user_text, run_input = _agent()._input_preprocessing(
        input=text,
        images=None,
        audio=None,
        files=None,
    )

    assert run_input.geo is not None
    assert run_input.geo.id == "geojson"
    assert run_input.geo.source == "text"
    assert '<geo_input id="geojson"/>' in user_text
    assert '"coordinates"' not in user_text
    assert "Register this area:" in user_text
