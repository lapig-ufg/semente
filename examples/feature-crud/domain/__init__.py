"""feature-crud domain: no tools of its own. The feature CRUD tools, the <feature_types> description
and the geo file come from the harness (see semente.yaml); importing sources registers the ROI hook."""

from semente.domain import DomainSpec

from . import sources  # noqa: F401  (registers the "osm_landuse" feature source)

domain_spec = DomainSpec(name="feature-crud")
