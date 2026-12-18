"""Generic CRUD of features (ROIs) with config-declared custom attributes and global geo-file sources.

Declare ``feature_types`` (and optionally ``geo_files``) in ``semente.yaml``; the harness adds the CRUD
tools and describes the types to the agent. The developer only writes an ROI hook:
``@feature_source("key")`` over ``fn(latitude, longitude)``. This is unrelated to the manifest
``features:`` toggles block. ``geo_files`` needs the ``geo`` extra (geopandas is imported lazily).
"""

from semente.features.geo_files import (
    GeoFileSource, get_geo_file, list_geo_files, register_geo_file, remove_geo_file,
)
from semente.features.manager import FeatureManager, configure, get_manager
from semente.features.model import (
    AttributeSpec, DuplicateFeatureError, Feature, FeatureError, FeatureNotFoundError, FeatureType,
    FeatureValidationError, InvalidGeometryError, RoiNotFoundError,
)
from semente.features.sources import FeatureSource, feature_source
from semente.features.store import FeatureStore, InMemoryFeatureStore, SqlFeatureStore

__all__ = [
    "Feature", "FeatureType", "AttributeSpec", "FeatureStore", "InMemoryFeatureStore", "SqlFeatureStore",
    "FeatureManager", "configure", "get_manager", "FeatureSource", "feature_source", "GeoFileSource",
    "register_geo_file", "get_geo_file", "list_geo_files", "remove_geo_file", "FeatureError",
    "FeatureValidationError", "InvalidGeometryError", "DuplicateFeatureError", "FeatureNotFoundError",
    "RoiNotFoundError",
]
