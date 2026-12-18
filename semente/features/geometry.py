"""GeoJSON geometry helpers for features: validation, area, bbox. Pure python; shapely only adds a validity check."""

from __future__ import annotations

import math
from typing import Any

from semente.features.model import InvalidGeometryError

_EARTH_RADIUS_M = 6_371_008.8  # same radius as BufferSource
_LONLAT_HINT = "coordinates must be lon/lat in EPSG:4326 (a projected CRS such as UTM is not accepted)"


def _position(pos: Any) -> list[float]:
    if (not isinstance(pos, (list, tuple)) or len(pos) < 2
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in pos)):
        raise InvalidGeometryError(f"invalid position {pos!r}")
    lon, lat = pos[0], pos[1]
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise InvalidGeometryError(f"position {pos[:2]!r} is out of range: {_LONLAT_HINT}")
    return [float(lon), float(lat)]


def _polygon(rings: Any) -> list[list[list[float]]]:
    if not isinstance(rings, (list, tuple)) or not rings:
        raise InvalidGeometryError("a polygon needs at least one ring")
    clean = []
    for ring in rings:
        if not isinstance(ring, (list, tuple)) or len(ring) < 4:
            raise InvalidGeometryError("a ring needs at least 4 positions")
        points = [_position(p) for p in ring]
        if points[0] != points[-1]:
            raise InvalidGeometryError("a ring must be closed (first position equals last)")
        clean.append(points)
    return clean


def _check_crs(geometry: dict) -> None:
    crs = geometry.get("crs")
    if crs is None:
        return
    name = str(((crs or {}).get("properties") or {}).get("name", "")) if isinstance(crs, dict) else str(crs)
    if "4326" not in name and "CRS84" not in name.upper():
        raise InvalidGeometryError(f"unsupported crs {name!r}: {_LONLAT_HINT}")


def validate_geometry(geometry: Any) -> dict:
    """A valid Polygon/MultiPolygon (or a Feature wrapping one) as a clean lon/lat geometry dict.

    Raises:
        InvalidGeometryError: wrong type, malformed or unclosed rings, out-of-range or
            non-lon/lat coordinates, a non-4326 ``crs`` member, or (with shapely) a
            topologically invalid shape such as a bow-tie.
    """
    if isinstance(geometry, dict) and geometry.get("type") == "Feature":
        geometry = geometry.get("geometry")
    if not isinstance(geometry, dict):
        raise InvalidGeometryError("geometry must be a GeoJSON object")
    _check_crs(geometry)
    kind, coords = geometry.get("type"), geometry.get("coordinates")
    if kind == "Polygon":
        clean = {"type": "Polygon", "coordinates": _polygon(coords)}
    elif kind == "MultiPolygon":
        if not isinstance(coords, (list, tuple)) or not coords:
            raise InvalidGeometryError("a MultiPolygon needs at least one polygon")
        clean = {"type": "MultiPolygon", "coordinates": [_polygon(p) for p in coords]}
    else:
        raise InvalidGeometryError(f"geometry type must be Polygon or MultiPolygon, got {kind!r}")
    try:
        from shapely.geometry import shape
        from shapely.validation import explain_validity
    except ImportError:
        return clean
    shp = shape(clean)
    if not shp.is_valid:
        raise InvalidGeometryError(f"invalid geometry: {explain_validity(shp)}")
    return clean


def _polygons(geometry: Any) -> list:
    """Polygon coordinate lists found in a GeoJSON geometry (recursing into collections)."""
    if not isinstance(geometry, dict):
        return []
    kind = geometry.get("type")
    if kind == "Polygon":
        return [geometry.get("coordinates")]
    if kind == "MultiPolygon":
        return list(geometry.get("coordinates") or [])
    if kind == "GeometryCollection":
        return [p for g in geometry.get("geometries") or [] for p in _polygons(g)]
    return []


def geometry_from_geo_input(geojson: Any) -> dict:
    """The polygonal content of the first feature of a GeoInput as one validated Polygon/MultiPolygon.

    Raises:
        InvalidGeometryError: when the input has no polygon or it is invalid.
    """
    if isinstance(geojson, dict) and geojson.get("type") == "FeatureCollection":
        candidates = [f.get("geometry") for f in geojson.get("features") or [] if isinstance(f, dict)]
    elif isinstance(geojson, dict) and geojson.get("type") == "Feature":
        candidates = [geojson.get("geometry")]
    else:
        candidates = [geojson]
    for geometry in candidates:
        polygons = _polygons(geometry)
        if polygons:
            merged = ({"type": "Polygon", "coordinates": polygons[0]} if len(polygons) == 1
                      else {"type": "MultiPolygon", "coordinates": polygons})
            return validate_geometry(merged)
    raise InvalidGeometryError("the geospatial input has no polygon")


def _polygon_rings(geometry: dict) -> list[list[list[list[float]]]]:
    return [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]


def _ring_area_m2(ring: list) -> float:
    """Spherical polygon area by the trapezoid formula (unsigned)."""
    total = 0.0
    for (lon1, lat1), (lon2, lat2) in zip(ring, ring[1:]):
        total += math.radians(lon2 - lon1) * (2 + math.sin(math.radians(lat1)) + math.sin(math.radians(lat2)))
    return abs(total) * _EARTH_RADIUS_M ** 2 / 2


def area_ha(geometry: dict) -> float:
    """Area in hectares on a sphere (holes subtracted), rounded to 2 decimals."""
    total = 0.0
    for rings in _polygon_rings(geometry):
        total += _ring_area_m2(rings[0]) - sum(_ring_area_m2(hole) for hole in rings[1:])
    return round(total / 10_000.0, 2)


def _positions(geometry: dict):
    for rings in _polygon_rings(geometry):
        for ring in rings:
            yield from ring


def bbox(geometry: dict) -> list[float]:
    """``[min_lon, min_lat, max_lon, max_lat]`` rounded to 6 decimals."""
    lons, lats = zip(*_positions(geometry))
    return [round(v, 6) for v in (min(lons), min(lats), max(lons), max(lats))]


def vertex_count(geometry: dict) -> int:
    return sum(1 for _ in _positions(geometry))


def check_search_radius(search_radius_m) -> None:
    """Raises ValueError unless the radius is a finite number > 0 (same rule as ``BufferSource``)."""
    if (not isinstance(search_radius_m, (int, float)) or isinstance(search_radius_m, bool)
            or not math.isfinite(search_radius_m) or search_radius_m <= 0):
        raise ValueError(f"search_radius_m must be a finite number > 0, got {search_radius_m!r}.")
