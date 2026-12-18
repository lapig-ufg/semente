"""ROI hook: write ONE function ``fn(latitude, longitude)`` and the harness does the rest."""

from __future__ import annotations

import math
from typing import Any, Callable, Optional

from semente.features.geometry import area_ha, validate_geometry
from semente.features.model import InvalidGeometryError
from semente.property_sources import (
    GeometryOrigin, PropertyCandidate, PropertySource, PropertySourceError, register_source,
)

# Vocabulary of issue #5 / #15: a feature source is exactly a property source.
FeatureSource = PropertySource

_NAME_KEYS = ("name", "nome", "label")


class _FunctionSource:
    """Adapts a ``fn(latitude, longitude)`` to the ``PropertySource`` protocol."""

    def __init__(self, key: str, fn: Callable, origin: GeometryOrigin):
        self.key, self.fn, self.origin = key, fn, origin

    def find_by_point(self, latitude: float, longitude: float, search_radius_m: float = 2000) -> list[PropertyCandidate]:
        """Raises ValueError for an invalid coordinate and PropertySourceError when the hook fails."""
        if not (isinstance(latitude, (int, float)) and isinstance(longitude, (int, float))
                and math.isfinite(latitude) and math.isfinite(longitude)
                and abs(latitude) <= 90 and abs(longitude) <= 180):
            raise ValueError(f"Invalid coordinate: ({latitude}, {longitude}).")
        try:
            result = self.fn(latitude, longitude)
            items = result if isinstance(result, list) else [] if result is None else [result]
            return [self._candidate(item, latitude, longitude) for item in items]
        except PropertySourceError:
            raise
        except InvalidGeometryError as exc:
            raise PropertySourceError("unavailable", f"invalid geometry from source {self.key!r}: {exc}") from exc
        except Exception as exc:
            raise PropertySourceError("unavailable", f"source {self.key!r} failed: {exc}") from exc

    def find_by_id(self, identifier: str) -> Optional[PropertyCandidate]:
        return None

    def _candidate(self, item: Any, lat: float, lon: float) -> PropertyCandidate:
        if isinstance(item, PropertyCandidate):
            return item
        if not isinstance(item, dict):
            raise InvalidGeometryError(f"hook must return a GeoJSON dict or PropertyCandidate, got {type(item).__name__}")
        props = (item.get("properties") if item.get("type") == "Feature" else None) or {}
        geometry = validate_geometry(item)
        name = next((str(props[k]) for k in _NAME_KEYS if props.get(k)), None)
        return PropertyCandidate(
            candidate_id=str(item.get("id") or props.get("id") or f"{self.key}-{lat:.5f}-{lon:.5f}"),
            origin=self.origin, source=self.key, geometry=geometry, area_ha=area_ha(geometry),
            name=name, distance_m=0.0, attributes=dict(props),
        )


def feature_source(key: str, *, origin: GeometryOrigin = GeometryOrigin.REGISTERED_BOUNDARY,
                   register: bool = True) -> Callable[[Callable], PropertySource]:
    """Decorator turning ``fn(latitude, longitude)`` into a registered feature source.

    ``fn`` returns a GeoJSON Polygon/MultiPolygon or Feature, a ``PropertyCandidate``, a list of
    them, or ``None`` when there is no ROI at the point. Enable it with ``property_sources: [key]``.
    """
    def decorator(fn: Callable) -> PropertySource:
        source = _FunctionSource(key, fn, origin)
        if register:
            register_source(key, lambda: source)
        return source

    return decorator
