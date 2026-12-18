"""Geo files as global feature sources (needs the ``geo`` extra; geopandas is imported lazily).

A registered geo file is a ``PropertySource`` named after the file: a point inside one of its
polygons returns that polygon. Registrations are process-wide and in memory; manifest
``geo_files`` are loaded at startup.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Optional

from semente.features.geometry import area_ha, check_search_radius
from semente.features.model import _NAME_RE
from semente.logging import log_warning
from semente.manifest import Manifest
from semente.property_sources import GeometryOrigin, enabled_keys, PropertyCandidate, get_source, register_source, unregister_source
from semente.services.geospatial.geojson_io import (
    SUPPORTED_EXTENSIONS, GeoFileError, UnsupportedFormatError, geopandas_import_available,
)

_geo_files: dict[str, "GeoFileSource"] = {}


class GeoFileSource:
    """Polygons of one file (any format ``geojson_io`` reads), reprojected to EPSG:4326 and loaded in memory."""

    origin = GeometryOrigin.REGISTERED_BOUNDARY

    def __init__(self, name: str, path: str | Path):
        """Raises FileNotFoundError, UnsupportedFormatError or GeoFileError (unreadable, no polygons, no geo extra)."""
        self.key, self.path = name, Path(path)
        if not self.path.is_file():
            raise FileNotFoundError(f"geo file not found: {self.path}")
        if self.path.suffix.lower() not in SUPPORTED_EXTENSIONS - {".shp", ".shx", ".dbf", ".prj", ".cpg"}:
            raise UnsupportedFormatError(f"unsupported geo file format {self.path.suffix!r}: {self.path}")
        if not geopandas_import_available():
            raise GeoFileError("geo files need the 'geo' extra: uv pip install -e '.[geo]'")
        self._load()

    def _load(self) -> None:
        from shapely.geometry import MultiPolygon
        from shapely.ops import unary_union
        from shapely.strtree import STRtree

        from semente.services.geospatial.geojson_io import (
            _clean_label, _collect_dataframes, _find_label_column, _normalize_layer, _safe_polygons,
        )

        try:
            with tempfile.TemporaryDirectory(prefix="geo_file_") as tmp:
                layers = _collect_dataframes(self.path.read_bytes(), self.path.name, Path(tmp))
        except GeoFileError as exc:
            raise GeoFileError(f"{self.path}: {exc}") from exc
        except Exception as exc:  # corrupted content surfaces as driver-specific errors
            raise GeoFileError(f"{self.path}: could not read the file ({exc})") from exc

        rows = []  # (geometry, column id or None, fallback id, name, attributes)
        for li, (_, _, gdf) in enumerate(layers):
            layer = _normalize_layer(gdf)
            min_x, min_y, max_x, max_y = layer.total_bounds
            if not (-180 <= min_x and max_x <= 180 and -90 <= min_y and max_y <= 90):
                raise GeoFileError(
                    f"{self.path}: coordinates are outside lon/lat range (x {min_x:g}..{max_x:g}, y {min_y:g}..{max_y:g}); "
                    "a file without a CRS is assumed to be EPSG:4326, so declare its real CRS (e.g. add a .prj)")
            label_col = _find_label_column(layer)
            id_col = next((c for c in layer.columns if str(c).lower() == "id"), None)
            plain = layer.drop(columns=layer.geometry.name)
            records = json.loads(plain.to_json(orient="records", date_format="iso")) if len(plain.columns) else [{}] * len(plain)
            for ri, geom in enumerate(layer.geometry):
                parts = _safe_polygons(geom)
                if not parts:
                    continue
                shape = parts[0] if len(parts) == 1 else MultiPolygon(parts)
                if not shape.is_valid:  # neighbouring or overlapping parts of one record: dissolve them
                    shape = unary_union(parts)
                raw_id = _clean_label(layer[id_col].iloc[ri]) if id_col is not None else None
                name = _clean_label(layer[label_col].iloc[ri]) if label_col else None
                rows.append((shape, raw_id, f"{li}-{ri}", name, records[ri]))
        if not rows:
            raise GeoFileError(f"{self.path}: the file has no polygons")

        ids = [r[1] for r in rows]
        use_column_ids = all(ids) and len(set(ids)) == len(ids)
        self._rows = {(r[1] if use_column_ids else r[2]): r for r in rows}
        self._ids = list(self._rows)
        self._tree = STRtree([r[0] for r in self._rows.values()])
        total = [r[0].bounds for r in rows]
        self._bounds = [round(v, 6) for v in (min(b[0] for b in total), min(b[1] for b in total),
                                              max(b[2] for b in total), max(b[3] for b in total))]

    def _candidate(self, row_id: str, distance_m: float = 0.0) -> PropertyCandidate:
        import shapely

        shape, _, _, name, attributes = self._rows[row_id]
        geometry = json.loads(shapely.to_geojson(shape))
        return PropertyCandidate(
            candidate_id=f"{self.key}:{row_id}", origin=self.origin, source=self.key, geometry=geometry,
            area_ha=area_ha(geometry), name=name, distance_m=distance_m, attributes=attributes,
        )

    def find_by_point(self, latitude: float, longitude: float, search_radius_m: float = 2000) -> list[PropertyCandidate]:
        """Polygons containing (or touching) the point; ``[]`` outside every polygon.

        ``search_radius_m`` is validated (finite, > 0) but otherwise ignored. Raises ValueError for an
        invalid coordinate or radius.
        """
        from shapely.geometry import Point

        check_search_radius(search_radius_m)
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (latitude, longitude)):
            raise ValueError(f"latitude and longitude must be numbers, got ({latitude!r}, {longitude!r}).")
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):  # NaN fails both comparisons
            raise ValueError(f"Invalid coordinate: ({latitude}, {longitude}).")
        hits = sorted(int(i) for i in self._tree.query(Point(longitude, latitude), predicate="intersects"))
        return [self._candidate(self._ids[i]) for i in hits]

    def find_by_id(self, identifier: str) -> Optional[PropertyCandidate]:
        """By row id, with or without the ``<name>:`` prefix."""
        row_id = identifier.removeprefix(f"{self.key}:")
        return self._candidate(row_id) if row_id in self._rows else None

    def info(self) -> dict:
        return {"name": self.key, "path": str(self.path), "features": len(self._rows), "bounds": self._bounds}


def register_geo_file(name: str, path: str | Path) -> GeoFileSource:
    """Loads ``path`` and registers it as the global feature source ``name``.

    Raises:
        ValueError: invalid name, or ``name`` already used by a geo file or another source.
        FileNotFoundError, GeoFileError: see ``GeoFileSource``.
    """
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise ValueError(f"geo file name {name!r} must match [a-z][a-z0-9_]*")
    if name in _geo_files:
        raise ValueError(f"geo file {name!r} is already registered")
    try:
        get_source(name)
    except KeyError:
        pass
    else:
        raise ValueError(f"{name!r} is already a registered source key")
    source = GeoFileSource(name, path)
    register_source(name, lambda: source)
    _geo_files[name] = source
    return source


def get_geo_file(name: str) -> GeoFileSource:
    """Raises KeyError for an unregistered name."""
    if name not in _geo_files:
        raise KeyError(f"unknown geo file {name!r}")
    return _geo_files[name]


def list_geo_files() -> list[dict]:
    return [source.info() for source in _geo_files.values()]


def remove_geo_file(name: str) -> None:
    """Unregisters the geo file and its source; raises KeyError when unknown."""
    get_geo_file(name)
    del _geo_files[name]
    unregister_source(name)


def load_geo_files(manifest: Manifest) -> list[GeoFileSource]:
    """Registers the manifest's ``geo_files`` (paths relative to the manifest); fails fast on a bad file.

    A name already registered for the same file is reused, so reconfiguring is idempotent. Warns for a
    geo file that is not listed in ``property_sources`` (it would never be used).
    """
    base = manifest.source_dir or Path.cwd()
    enabled = enabled_keys(manifest)
    loaded = []
    for name, raw in manifest.geo_files.items():
        path = (base / raw).resolve()
        current = _geo_files.get(name)
        if current and current.path == path:
            loaded.append(current)
            continue
        loaded.append(register_geo_file(name, path))
        if name not in enabled:
            log_warning(f"features: geo file {name!r} is registered but not in property_sources; it will not be used")
    return loaded
