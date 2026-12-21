"""``FeatureManager``: generic CRUD of features over a store, typed attributes and enabled ROI sources."""

from __future__ import annotations

import math
import threading
import uuid
from datetime import datetime, timezone
from typing import Callable, Optional

from semente.features.geo_files import list_geo_files, load_geo_files
from semente.features.geometry import area_ha, validate_geometry
from semente.features.model import (
    MAX_NAME_LENGTH, Feature, FeatureType, FeatureNotFoundError, FeatureValidationError, InvalidGeometryError,
    RoiNotFoundError, parse_feature_types,
)
from semente.features.store import FeatureStore
from semente.logging import log_info, log_warning
from semente.manifest import Manifest
from semente.property_sources import (
    PropertySource, PropertySourceError, enabled_keys, enabled_sources, get_source, registered_keys,
)

_manager: Optional["FeatureManager"] = None

_PREAMBLE = """\
Features are the user's regions of interest (ROIs), stored by the harness. Manage them only with
create_feature, get_feature, list_features, update_feature and delete_feature; never invent ids.
create_feature finds the boundary from latitude/longitude through the sources below, or uses the
geospatial file sent in this turn. Pass attributes as a JSON object string."""


def _check_point(latitude, longitude) -> None:
    for label, value, limit in (("latitude", latitude, 90), ("longitude", longitude, 180)):
        if (not isinstance(value, (int, float)) or isinstance(value, bool)
                or not math.isfinite(value) or abs(value) > limit):
            raise FeatureValidationError(f"{label} must be a number between -{limit} and {limit}, got {value!r}")


def _check_owner(owner_id) -> None:
    if owner_id is not None and not isinstance(owner_id, str):
        raise FeatureValidationError(f"owner_id must be a string or None, got {type(owner_id).__name__}")


def _check_name(name: Optional[str]) -> None:
    if name is not None and (not isinstance(name, str) or len(name) > MAX_NAME_LENGTH):
        raise FeatureValidationError(f"name must be a string of at most {MAX_NAME_LENGTH} characters")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class FeatureManager:
    """Create, read, list, update and delete features. ``owner_id=None`` means no owner scoping."""

    def __init__(self, types: dict[str, FeatureType], store: FeatureStore, manifest: Optional[Manifest] = None,
                 sources: Optional[Callable[[], list[PropertySource]]] = None):
        self.types, self.store = types, store
        self._sources = sources or (lambda: enabled_sources(manifest))
        self._lock = threading.Lock()  # serializes read-modify-write updates inside this process

    def _type(self, name: str) -> FeatureType:
        if name not in self.types:
            raise FeatureValidationError(f"unknown feature type {name!r} (known: {', '.join(self.types)})")
        return self.types[name]

    def _roi_from_point(self, latitude: float, longitude: float, only: Optional[str] = None):
        """``(candidate, validated geometry)`` of the first usable polygon, sources in priority order.

        A source that fails, rejects the coordinate or returns an invalid geometry is skipped. With ``only``,
        just that source key is asked (whether or not it is enabled); an unregistered key is a
        ``FeatureValidationError``.
        """
        last_error = None
        sources = self._sources()
        if only is not None:
            sources = [s for s in sources if getattr(s, "key", None) == only]
            if not sources:
                try:
                    sources = [get_source(only)]
                except KeyError:
                    raise FeatureValidationError(
                        f"unknown feature source {only!r} (registered: {', '.join(registered_keys()) or 'none'})") from None
        for source in sources:
            try:
                candidates = source.find_by_point(latitude, longitude)
            except PropertySourceError as exc:
                log_warning(f"features: source {source.key!r} failed ({exc.kind}): {exc}")
                last_error = exc
                continue
            except ValueError as exc:
                log_warning(f"features: source {source.key!r} rejected the coordinate: {exc}")
                last_error = PropertySourceError("unavailable", f"source {source.key!r} rejected the coordinate: {exc}")
                continue
            for candidate in candidates:
                try:
                    return candidate, validate_geometry(candidate.geometry)
                except InvalidGeometryError as exc:
                    log_warning(f"features: source {source.key!r} returned an invalid geometry, skipped: {exc}")
        if last_error is not None:
            raise last_error
        raise RoiNotFoundError(f"no source returned a polygon at ({latitude}, {longitude})")

    def create(self, type: str, *, owner_id: Optional[str] = None, name: Optional[str] = None,
               attributes: Optional[dict] = None, geometry: Optional[dict] = None,
               latitude: Optional[float] = None, longitude: Optional[float] = None,
               id: Optional[str] = None, source: Optional[str] = None) -> Feature:
        """Creates a feature from a ``geometry`` or from a point resolved by the ROI sources.

        ``source`` has two meanings. With latitude/longitude it restricts the lookup to that one source key
        (even if not enabled); without a ``source`` all enabled sources are tried in priority order. With a
        ``geometry`` it is only the label stored on the feature (default ``"manual"``).

        Raises:
            FeatureValidationError: unknown type, bad attributes/geometry/id, or not exactly one of
                ``geometry`` / (``latitude`` + ``longitude``).
            RoiNotFoundError: no source has a polygon at the point.
            PropertySourceError: every source failed.
            DuplicateFeatureError: ``id`` already exists.
        """
        ftype = self._type(type)
        by_point = latitude is not None or longitude is not None
        if by_point == (geometry is not None) or (by_point and (latitude is None or longitude is None)):
            raise FeatureValidationError("give either a geometry or both latitude and longitude")
        if by_point:
            _check_point(latitude, longitude)
        _check_name(name)
        _check_owner(owner_id)
        if id is not None and not (isinstance(id, str) and 0 < len(id) <= 64):
            raise FeatureValidationError("id must be a string of 1 to 64 characters")
        values = ftype.validate_attributes(attributes)
        source_id = None
        if by_point:
            candidate, geometry = self._roi_from_point(latitude, longitude, only=source)
            area = candidate.area_ha or area_ha(geometry)
            source, source_id = candidate.source, candidate.candidate_id
            name = name or (candidate.name or "")[:MAX_NAME_LENGTH] or None
        else:
            geometry = validate_geometry(geometry)
            area, source = area_ha(geometry), source or "manual"
        now = _now()
        return self.store.add(Feature(
            id=id or uuid.uuid4().hex, type=type, geometry=geometry, owner_id=owner_id, name=name,
            attributes=values, source=source, source_id=source_id, area_ha=area, created_at=now, updated_at=now))

    def get(self, feature_id: str, owner_id: Optional[str] = None) -> Optional[Feature]:
        """None when absent or owned by someone else."""
        feature = self.store.get(feature_id)
        return feature if feature and (owner_id is None or feature.owner_id == owner_id) else None

    def list(self, owner_id: Optional[str] = None, type: Optional[str] = None) -> list[Feature]:
        return self.store.list(owner_id=owner_id, type=type)

    def update(self, feature_id: str, *, owner_id: Optional[str] = None, name: Optional[str] = None,
               attributes: Optional[dict] = None, geometry: Optional[dict] = None) -> Feature:
        """Partial update: ``attributes`` are merged (a ``None`` value removes the key) and the result is
        fully revalidated; a new ``geometry`` is validated and the area recomputed. The type is immutable.

        Raises:
            FeatureNotFoundError: absent or owned by someone else.
            FeatureValidationError: invalid attributes or geometry.
        """
        _check_name(name)
        _check_owner(owner_id)
        if attributes is not None and not isinstance(attributes, dict):
            raise FeatureValidationError(f"attributes must be a mapping, got {type(attributes).__name__}")
        with self._lock:
            current = self.get(feature_id, owner_id)
            if current is None:
                raise FeatureNotFoundError(f"feature {feature_id!r} not found")
            merged = {**current.attributes, **(attributes or {})}
            merged = {k: v for k, v in merged.items() if v is not None}
            changes = {"attributes": self._type(current.type).validate_attributes(merged), "updated_at": _now()}
            if name is not None:
                changes["name"] = name
            if geometry is not None:
                changes["geometry"] = validate_geometry(geometry)
                changes["area_ha"] = area_ha(changes["geometry"])
            return self.store.replace(current.model_copy(update=changes))

    def delete(self, feature_id: str, owner_id: Optional[str] = None) -> None:
        """Raises FeatureNotFoundError when absent or owned by someone else."""
        if self.get(feature_id, owner_id) is None:
            raise FeatureNotFoundError(f"feature {feature_id!r} not found")
        self.store.delete(feature_id)

    def describe(self) -> str:
        """The ``<feature_types>`` block appended to the agent instructions; ``""`` without types."""
        if not self.types:
            return ""
        geo = {info["name"]: info for info in list_geo_files()}
        sources = [f"{s.key} (geo file, {geo[s.key]['features']} polygon{'s' * (geo[s.key]['features'] != 1)})" if s.key in geo else s.key
                   for s in self._sources()]
        lines = [t.describe() for t in self.types.values()]
        return "\n".join(["<feature_types>", _PREAMBLE, "Types:", *lines,
                          f"Sources (priority order): {', '.join(sources) or 'none'}.", "</feature_types>"])


def _default_store() -> FeatureStore:
    from semente.features.store import SqlFeatureStore

    return SqlFeatureStore()


def configure(manifest: Manifest, store: Optional[FeatureStore] = None,
              types: Optional[dict[str, FeatureType]] = None) -> Optional[FeatureManager]:
    """Builds the process-wide manager from ``manifest.feature_types`` (None when none are declared)
    and registers the manifest's ``geo_files``. Raises on a missing or corrupted geo file."""
    global _manager
    types = types if types is not None else parse_feature_types(manifest.feature_types)
    if not types:
        _manager = None
        return None
    load_geo_files(manifest)
    enabled = enabled_keys(manifest)
    _manager = FeatureManager(types, store or _default_store(), manifest)
    log_info(f"features: types={','.join(types)} sources={','.join(enabled)}")
    return _manager


def get_manager() -> FeatureManager:
    if _manager is None:
        raise RuntimeError("features not configured: declare feature_types in semente.yaml")
    return _manager
