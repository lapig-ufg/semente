"""Conversion of geospatial documents to a single GeoJSON ``FeatureCollection``.

Engine-neutral geo intake: handles the user-facing
formats

    - ``.zip`` (shapefile or any vector file inside)
    - ``.rar`` (shapefile or any vector file inside)
    - ``.kmz`` / ``.kml``
    - ``.geojson`` / ``.json`` (pass-through)

The output is always a GeoJSON ``FeatureCollection`` reprojected to EPSG:4326.
A single layer produces a ``Polygon`` or ``MultiPolygon``. Several layers are
preserved as a ``GeometryCollection`` of per-layer ``MultiPolygon`` geometries
(the valid GeoJSON "multipolygon of multipolygons" form). Polygon labels are
preserved per layer.

Depends on the optional ``geo`` extra (geopandas, shapely, pyproj, rarfile);
``geopandas_import_available()`` lets callers degrade gracefully when it is
absent.

External interface:
    convert_geo_file_to_geojson  -- bytes of any supported file to GeoJSON bytes
    resolve_geo_filename         -- filename with a supported extension (sniffing)
    save_debug_json              -- best-effort debug dump under tmp/ (dev only)
    GeoFileError                 -- user-facing conversion failure
    UnsupportedFormatError       -- not a geo-intake format (silently ignorable)
"""

import json
import os
import re
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, List, Optional, Union

from semente.logging import log_error, log_warning

_HECTARES_PER_SQUARE_METER = 1.0 / 10_000.0
_WGS84_EPSG = 4326

# Extensions accepted at intake and converted here. Shapefile components are
# accepted so intake can return the explicit "send a .zip/.rar" message.
SUPPORTED_EXTENSIONS = {
    ".zip",
    ".rar",
    ".kmz",
    ".kml",
    ".geojson",
    ".json",
    ".gpkg",
    ".shp",
    ".shx",
    ".dbf",
    ".prj",
    ".cpg",
}

SHAPEFILE_EXTENSIONS = {".shp", ".shx", ".dbf", ".prj", ".cpg"}

# Vector extensions looked up inside archives.
_ARCHIVE_VECTOR_EXTENSIONS = {".shp", ".kml", ".geojson", ".json", ".gpkg"}

# Attribute columns (case-insensitive, in priority order) that may carry the
# name of each polygon in the source file.
_LABEL_COLUMNS = ("name", "nome", "piquete", "label")

# Placeholder used while extracting pasted GeoJSON; the harness replaces it
# with the final <geo_input id="..."/> marker.
GEO_INPUT_PLACEHOLDER = "{{GEO_INPUT}}"

GEOJSON_TYPES = {
    "FeatureCollection",
    "Feature",
    "GeometryCollection",
    "Point",
    "MultiPoint",
    "LineString",
    "MultiLineString",
    "Polygon",
    "MultiPolygon",
}

_GEOJSON_START_RE = re.compile(r'\{\s*"')
_GEOJSON_MAX_OBJECTS = 20
_GEOJSON_MAX_CANDIDATES = 200
_GEOJSON_MAX_CHARS = 10_000_000


class GeoFileError(ValueError):
    """Raised when a supported file cannot be converted to a usable GeoJSON."""


class UnsupportedFormatError(GeoFileError):
    """Raised when the file format is not a supported geo-intake format."""


def is_geojson_object(value: Any) -> bool:
    """Whether ``value`` is a structurally valid GeoJSON object."""
    if not isinstance(value, dict):
        return False
    geojson_type = value.get("type")
    if geojson_type not in GEOJSON_TYPES:
        return False
    if geojson_type == "FeatureCollection":
        return isinstance(value.get("features"), list)
    if geojson_type == "Feature":
        return "geometry" in value
    if geojson_type == "GeometryCollection":
        return isinstance(value.get("geometries"), list)
    return "coordinates" in value


def parse_geojson_object(value: Union[dict, bytes, bytearray, str]) -> dict:
    """Parse a dict/bytes/str payload into a validated GeoJSON object.

    Raises:
        UnsupportedFormatError: When the payload is not valid GeoJSON.
    """
    if isinstance(value, dict):
        obj = value
    elif isinstance(value, (bytes, bytearray)):
        try:
            obj = json.loads(bytes(value).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise UnsupportedFormatError(
                "The content is not valid GeoJSON."
            ) from error
    elif isinstance(value, str):
        try:
            obj = json.loads(value)
        except json.JSONDecodeError as error:
            raise UnsupportedFormatError(
                "The content is not valid GeoJSON."
            ) from error
    else:
        raise UnsupportedFormatError("Unsupported GeoJSON payload.")

    if not is_geojson_object(obj):
        raise UnsupportedFormatError(
            "The JSON is not a GeoJSON object "
            "(FeatureCollection, Feature or geometry)."
        )
    return obj


def _find_json_object_end(text: str, start: int) -> Optional[int]:
    """Index just after the balanced JSON object beginning at ``start``."""
    depth = 0
    in_string = False
    escape = False
    for index in range(start, len(text)):
        character = text[index]
        if in_string:
            if escape:
                escape = False
            elif character == "\\":
                escape = True
            elif character == '"':
                in_string = False
            continue
        if character == '"':
            in_string = True
        elif character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if depth == 0:
                return index + 1
    return None


def _fence_span(text: str, start: int, end: int) -> tuple[int, int]:
    """Expand a JSON span to the surrounding Markdown code fence, if any."""
    opening = text.rfind("```", 0, start)
    if opening == -1:
        return start, end
    closing = text.find("```", end)
    if closing == -1:
        return start, end
    return opening, closing + 3


def extract_geojson_from_text(text: str) -> tuple[str, list[dict]]:
    """Extract pasted GeoJSON objects from user text.

    Returns:
        Tuple ``(cleaned_text, objects)``. Every extracted object is replaced
        by ``GEO_INPUT_PLACEHOLDER`` so the caller can insert the final
        ``<geo_input id="..."/>`` marker once the GeoInput id is known.
    """
    if not text or len(text) > _GEOJSON_MAX_CHARS:
        return text, []

    found: list[tuple[int, int, dict]] = []
    candidates = 0
    for match in _GEOJSON_START_RE.finditer(text):
        start = match.start()
        if any(existing_start <= start < existing_end for existing_start, existing_end, _ in found):
            continue
        candidates += 1
        if candidates > _GEOJSON_MAX_CANDIDATES:
            break
        end = _find_json_object_end(text, start)
        if end is None:
            continue
        try:
            obj = json.loads(text[start:end])
        except json.JSONDecodeError:
            continue
        if not is_geojson_object(obj):
            continue
        found.append((start, end, obj))
        if len(found) >= _GEOJSON_MAX_OBJECTS:
            break

    if not found:
        return text, []

    # Expand each span to its Markdown fence, then merge overlaps. Two
    # GeoJSON objects in one fence become one placeholder (only one GeoInput
    # is supported per run); separate objects keep separate placeholders.
    spans = sorted(_fence_span(text, start, end) for start, end, _ in found)
    merged: list[tuple[int, int]] = []
    for span_start, span_end in spans:
        if merged and span_start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], span_end))
        else:
            merged.append((span_start, span_end))

    cleaned = text
    for span_start, span_end in reversed(merged):
        cleaned = (
            cleaned[:span_start] + GEO_INPUT_PLACEHOLDER + cleaned[span_end:]
        )

    return cleaned, [obj for _, _, obj in found]


def geopandas_import_available() -> bool:
    """Whether the geo stack (geopandas + shapely) is importable."""
    try:
        import geopandas  # noqa: F401
        import shapely  # noqa: F401

        return True
    except ImportError:
        return False


_DEBUG_DIR = Path.cwd() / "tmp" / "geojson_debug"


def debug_enabled() -> bool:
    """Whether the geojson debug dumps are enabled (non-production env)."""
    return os.getenv("APP_ENV", "").lower() in ("development", "dev", "stagging", "staging")


def save_debug_json(payload: Union[bytes, str, dict], label: str) -> Path | None:
    """Saves a GeoJSON payload under ``tmp/geojson_debug`` for debugging.

    Best-effort: any failure only logs a warning and never breaks the flow.
    Disabled outside development/staging environments.

    Args:
        payload: Raw bytes, string or parsed mapping to write.
        label: Short description included in the filename.

    Returns:
        The written path, or None when disabled or on failure.
    """
    if not debug_enabled():
        return None

    try:
        _DEBUG_DIR.mkdir(parents=True, exist_ok=True)

        if isinstance(payload, dict):
            text = json.dumps(payload, ensure_ascii=False)
        elif isinstance(payload, (bytes, bytearray)):
            text = bytes(payload).decode("utf-8", errors="replace")
        else:
            text = str(payload)

        safe_label = re.sub(r"[^A-Za-z0-9_.-]+", "_", label).strip("_") or "geojson"
        filename = f"{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{safe_label}.json"
        path = _DEBUG_DIR / filename
        path.write_text(text, encoding="utf-8")
        return path
    except Exception as error:  # pragma: no cover - defensive
        log_warning(f"geojson_io: failed to save debug json ({label}): {error}")
        return None


_ZIP_MAGIC = b"PK\x03\x04"
_RAR_MAGIC = b"Rar!\x1a\x07"


def _sniff_extension(content: bytes) -> str | None:
    """Detects a supported geo extension from the file magic bytes."""
    if content.startswith(_ZIP_MAGIC):
        return ".zip"
    if content.startswith(_RAR_MAGIC):
        return ".rar"
    if content.startswith(b"SQLite format 3\x00") and content[68:72] == b"GPKG":
        return ".gpkg"
    if content[:4] == b"\x00\x00\x27\x0a":
        return ".shp"
    head = content[:512].lstrip()
    if head.startswith(b"<?xml") or head.startswith(b"<kml"):
        return ".kml"
    if head.startswith(b"{") or head.startswith(b"["):
        return ".geojson"
    return None


def resolve_geo_filename(filename: str, content: bytes) -> str:
    """Returns a filename with a supported extension, sniffing when needed."""
    suffix = Path(filename or "").suffix.lower()
    if suffix in SUPPORTED_EXTENSIONS:
        return filename

    sniffed = _sniff_extension(content)
    if sniffed is None:
        return filename

    stem = Path(filename).stem if filename else "upload"
    return f"{stem}{sniffed}"


# =====================================================================
# Reading and normalization (lazy geopandas/shapely imports)
# =====================================================================


def _polygon_parts(geometry) -> List["Polygon"]:  # noqa: F821
    """Recursively extracts the polygonal parts of a shapely geometry."""
    import shapely

    if geometry is None or geometry.is_empty:
        return []

    geom_type = geometry.geom_type
    if geom_type == "Polygon":
        return [geometry]
    if geom_type == "MultiPolygon":
        return list(geometry.geoms)
    if geom_type == "GeometryCollection":
        parts: List[Polygon] = []
        for sub_geometry in geometry.geoms:
            parts.extend(_polygon_parts(sub_geometry))
        return parts
    return []


def _safe_polygons(geometry) -> List["Polygon"]:  # noqa: F821
    """Returns the polygonal parts of ``geometry``, repairing invalid shapes.

    Repair is applied to each part individually. Calling ``make_valid`` on a
    whole MultiPolygon whose parts overlap (a common case for adjacent
    paddocks) would merge them into a single geometry and lose the paddock
    boundaries, so every part is validated on its own.
    """
    import shapely

    try:
        if geometry is None or geometry.is_empty:
            return []

        parts: List[Polygon] = []
        for part in _polygon_parts(geometry):
            if part.is_valid:
                parts.append(part)
                continue
            try:
                parts.extend(_polygon_parts(shapely.make_valid(part)))
            except Exception as error:  # pragma: no cover - defensive
                log_warning(f"geojson_io: invalid geometry skipped ({error})")
        return parts
    except Exception as error:  # pragma: no cover - defensive
        log_warning(f"geojson_io: invalid geometry skipped ({error})")
        return []


def _read_layers(
    path: Path, driver: str | None = None
) -> List[tuple[str, Optional[str], "gpd.GeoDataFrame"]]:  # noqa: F821
    """Reads every vector layer of ``path`` (KML folders become layers).

    Returns ``(source_file, layer_name, GeoDataFrame)`` triples so the
    converter can preserve layer boundaries in the output GeoJSON.
    """
    import geopandas as gpd

    layers: List[tuple[str, Optional[str], gpd.GeoDataFrame]] = []
    try:
        layer_names = [str(name) for name in gpd.list_layers(path)["name"]]
    except Exception:
        layer_names = [None]

    for layer_name in layer_names:
        try:
            kwargs = {"driver": driver} if driver else {}
            if layer_name is not None:
                kwargs["layer"] = layer_name
            gdf = gpd.read_file(path, **kwargs)
        except Exception as error:
            log_warning(f"geojson_io: failed reading layer {layer_name} of {path.name}: {error}")
            continue

        if gdf is None or gdf.empty:
            continue
        layers.append((path.name, layer_name, gdf))

    if not layers:
        raise GeoFileError(
            f"Could not read any layer from file {path.name}. "
            "Check that the file is intact."
        )
    return layers


def _read_vector_file(
    path: Path,
) -> List[tuple[str, Optional[str], "gpd.GeoDataFrame"]]:  # noqa: F821
    """Reads a single vector file, choosing the driver by extension."""
    suffix = path.suffix.lower()

    if suffix == ".kmz":
        return _read_layers(path, driver="LIBKML")
    if suffix == ".kml":
        try:
            return _read_layers(path, driver="LIBKML")
        except GeoFileError:
            return _read_layers(path, driver="KML")
    return _read_layers(path)


def _extract_archive(content: bytes, filename: str, destination: Path) -> None:
    """Extracts a zip/rar archive into ``destination``."""
    suffix = Path(filename).suffix.lower()

    if suffix == ".zip":
        archive_path = destination / filename
        archive_path.write_bytes(content)
        try:
            with zipfile.ZipFile(archive_path) as archive:
                archive.extractall(destination)
        except zipfile.BadZipFile as error:
            raise GeoFileError(
                "The uploaded .zip file is invalid or corrupted."
            ) from error
        return

    try:
        import rarfile
    except ImportError as error:  # pragma: no cover - dependency check
        raise GeoFileError(
            "Support for .rar files is not available on the server at the moment. "
            "Send the file as .zip or .kmz."
        ) from error

    archive_path = destination / filename
    archive_path.write_bytes(content)
    try:
        with rarfile.RarFile(archive_path) as archive:
            archive.extractall(destination)
    except rarfile.RarCannotExec as error:
        raise GeoFileError(
            "Could not extract the .rar file: the extractor is not installed "
            "on the server. Send the file as .zip or .kmz."
        ) from error
    except Exception as error:
        raise GeoFileError(
            f"Could not extract the .rar file. Check that it is intact. "
            f"Details: {error}"
        ) from error


def _collect_dataframes(
    content: bytes, filename: str, workdir: Path
) -> List[tuple[str, Optional[str], "gpd.GeoDataFrame"]]:  # noqa: F821
    """Loads all vector layers contained in the uploaded file."""
    suffix = Path(filename).suffix.lower()

    if suffix in (".zip", ".rar"):
        archive_dir = workdir / "archive"
        archive_dir.mkdir()
        _extract_archive(content, filename, archive_dir)

        vector_files = sorted(
            p for p in archive_dir.rglob("*") if p.suffix.lower() in _ARCHIVE_VECTOR_EXTENSIONS
        )
        if not vector_files:
            raise GeoFileError(
                "The uploaded file contains no shapefile (.shp), KML or GeoJSON. "
                "Send a .zip/.rar with the shapefile files."
            )

        layers: List[tuple[str, Optional[str], gpd.GeoDataFrame]] = []
        for vector_file in vector_files:
            try:
                layers.extend(_read_vector_file(vector_file))
            except GeoFileError:
                continue
        if not layers:
            raise GeoFileError(
                "Could not read the vector files contained in the uploaded file."
            )
        return layers

    file_path = workdir / filename
    file_path.write_bytes(content)
    return _read_vector_file(file_path)


def _normalize_layer(gdf: "gpd.GeoDataFrame") -> "gpd.GeoDataFrame":  # noqa: F821
    """Reprojects to WGS84 and drops Z.

    Geometry validity is handled per-part by ``_safe_polygons`` (calling
    ``make_valid`` here on a whole MultiPolygon with overlapping parts would
    merge adjacent paddocks).
    """
    import shapely

    if gdf.crs is None:
        log_warning("geojson_io: file has no coordinate reference system; assuming EPSG:4326")
        gdf = gdf.set_crs(_WGS84_EPSG)
    elif gdf.crs.to_epsg() != _WGS84_EPSG:
        gdf = gdf.to_crs(_WGS84_EPSG)

    gdf = gdf[gdf.geometry.notna()].copy()
    gdf["geometry"] = gdf.geometry.apply(shapely.force_2d)
    return gdf


def _find_label_column(gdf: "gpd.GeoDataFrame") -> Optional[str]:  # noqa: F821
    """Returns the column holding the polygon names, or None when absent."""
    by_lower = {str(column).lower(): column for column in gdf.columns}
    for candidate in _LABEL_COLUMNS:
        if candidate in by_lower:
            return by_lower[candidate]
    return None


def _clean_label(value) -> Optional[str]:
    """Normalizes a source attribute value to a usable label (or None)."""
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value).strip()
    if not text or text.lower() in ("nan", "none"):
        return None
    return text


def convert_geo_file_to_geojson(content: bytes, filename: str) -> bytes:
    """Converts any supported geospatial document to topology-preserving GeoJSON.

    - One layer with one polygonal part -> a ``Polygon``.
    - One layer with several parts -> a ``MultiPolygon``.
    - Several layers -> a ``GeometryCollection`` of per-layer
      ``MultiPolygon`` geometries inside a single Feature (a valid
      "multipolygon of multipolygons" representation).

    Polygon labels are preserved per layer and stay aligned with the polygon
    parts.

    Args:
        content: Raw bytes of the uploaded file.
        filename: Original filename (used to detect the format).

    Returns:
        GeoJSON ``FeatureCollection`` bytes in EPSG:4326.

    Raises:
        GeoFileError: When the file cannot be read or contains no polygon.
    """
    import geopandas  # noqa: F401
    from shapely.geometry import GeometryCollection, MultiPolygon, Polygon, mapping

    suffix = Path(filename or "").suffix.lower()
    if suffix in SHAPEFILE_EXTENSIONS:
        raise GeoFileError(
            "Shapefile files (.shp/.shx/.dbf/.prj/.cpg) must be sent inside a "
            ".zip or .rar together with all shapefile components."
        )
    if suffix not in SUPPORTED_EXTENSIONS:
        raise UnsupportedFormatError(
            f"Unsupported format ({suffix or 'unknown'}). "
            "Send a .zip, .rar, .kmz, .kml, .geojson or .gpkg file."
        )

    with tempfile.TemporaryDirectory(prefix="geojson_io_") as tmp:
        layers = _collect_dataframes(content, filename, Path(tmp))

    layer_geometries: List[Union[Polygon, MultiPolygon]] = []
    layer_source_files: List[str] = []
    layer_names: List[Optional[str]] = []
    layer_polygon_counts: List[int] = []
    layer_labels: List[List[Optional[str]]] = []

    for source_file, layer_name, gdf in layers:
        polygons: List[Polygon] = []
        labels: List[Optional[str]] = []
        try:
            layer = _normalize_layer(gdf)
            label_column = _find_label_column(layer)
            for index, geometry in enumerate(layer.geometry):
                parts = _safe_polygons(geometry)
                label = (
                    _clean_label(layer[label_column].iloc[index])
                    if label_column
                    else None
                )
                polygons.extend(parts)
                labels.extend([label] * len(parts))
        except Exception as error:
            log_error(
                f"geojson_io: failed processing layer {layer_name} of "
                f"{source_file}: {type(error).__name__}: {error}",
                exc_info=True,
            )
            continue

        if not polygons:
            continue

        if len(polygons) == 1:
            layer_geometry: Union[Polygon, MultiPolygon] = polygons[0]
        else:
            layer_geometry = MultiPolygon(polygons)

        layer_geometries.append(layer_geometry)
        layer_source_files.append(source_file)
        layer_names.append(layer_name)
        layer_polygon_counts.append(len(polygons))
        layer_labels.append(labels)

    if not layer_geometries:
        raise GeoFileError(
            "No polygon was found in the uploaded file. "
            "Only files with polygons are accepted (property boundaries or paddocks)."
        )

    if len(layer_geometries) == 1:
        feature_geometry: Any = layer_geometries[0]
        properties = {
            "source_file": layer_source_files[0],
            "layer": layer_names[0],
            "polygon_count": layer_polygon_counts[0],
            "polygon_labels": layer_labels[0],
        }
    else:
        # GeoJSON has no MultiPolygon<MultiPolygon>; a GeometryCollection of
        # per-layer MultiPolygons is the standard nested representation.
        multi_polygons = [
            geometry
            if isinstance(geometry, MultiPolygon)
            else MultiPolygon([geometry])
            for geometry in layer_geometries
        ]
        feature_geometry = GeometryCollection(multi_polygons)
        properties = {
            "source_file": filename,
            "source_files": layer_source_files,
            "layer_names": layer_names,
            "polygon_counts": layer_polygon_counts,
            "polygon_labels": layer_labels,
        }

    feature_collection = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": properties,
                "geometry": mapping(feature_geometry),
            }
        ],
    }

    return json.dumps(feature_collection, ensure_ascii=False).encode("utf-8")