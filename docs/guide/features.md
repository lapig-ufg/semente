# Features (ROIs)

A **feature** is a region of interest (ROI): a polygon plus the attributes your
app cares about (a farm, a plot, a protected area). The harness owns the CRUD,
storage, validation and the agent tools; you declare the feature types in the
manifest and write **one function**: given a coordinate, return the ROI.

> Unrelated to the manifest `features:` block, which holds framework toggles
> (`tts`, `guardrails`, ...). Feature types live under `feature_types:`.

## 1. Declare feature types

```yaml
property_sources: [plots, osm_landuse, buffer]   # where ROIs come from, in priority order
geo_files:
  plots: data/plots_utm22s.geojson               # path relative to semente.yaml
feature_types:
  farm:
    description: A rural property registered by the user
    attributes:
      owner_name: {type: str, required: true, description: Owner's name}
      herd_size: {type: int, default: 0, description: Head of cattle}
      crop: {type: str, choices: [soy, corn, pasture]}
      irrigated: bool                            # shorthand for {type: bool}
```

An attribute has `type` (`str`, `int`, `float`, `bool`), and optionally
`description`, `required`, `default` and `choices`. Validation is strict: no
coercion (`"3"` is not an `int`; a `bool` is not a number; an `int` is accepted
for `float`), unknown attributes are rejected, and every problem is reported at
once. A bad definition fails at startup with the path (`feature_types.farm: ...`).

When `feature_types` is declared, the harness appends a `<feature_types>` block to
the agent instructions (types, attributes with types, defaults and choices, and
the enabled sources) and adds five tools: `create_feature`, `get_feature`,
`list_features`, `update_feature`, `delete_feature`. Each user sees only their own
features. Without `feature_types`, nothing changes. Tool descriptions live in
`tools.yml` (`feature_tools`) and can be localized like any other.

## 2. Write the ROI hook (the only code you write)

```python
from semente.features import feature_source

@feature_source("my_registry")
def my_registry(latitude: float, longitude: float):
    # Return a GeoJSON Polygon/MultiPolygon (or Feature), a PropertyCandidate,
    # a list of them, or None when there is no ROI at this point.
    ...
```

The decorator registers a [property source](property-sources.md) (a `FeatureSource` is the
same thing), validates coordinates and the returned geometry, builds the
candidate (id, name and attributes from a Feature's `id`/`properties`) and maps
failures to `PropertySourceError`. Enable it by listing its key in
`property_sources`. Use `PropertySourceError("timeout" | "unavailable", ...)` for
network trouble; the manager then tries the next source. Full example:
`examples/feature-crud/domain/sources.py` (OpenStreetMap via Overpass).

`create_feature` with a latitude/longitude asks the enabled sources in order and takes the
first polygon found. Without coordinates it uses the geospatial file the user sent
in the same turn.

## 3. Geo files as a global source

A geo file (`.geojson`, `.gpkg`, `.kml`/`.kmz`, or a `.zip` with a shapefile) can be
registered once and serve every user. Needs the `geo` extra
(`uv pip install -e '.[geo]'`).

```python
from semente.features import register_geo_file, list_geo_files, get_geo_file, remove_geo_file

register_geo_file("plots", "data/plots.gpkg")   # name: [a-z][a-z0-9_]*
get_geo_file("plots").find_by_point(-16.604, -49.268)   # polygons containing the point
list_geo_files(); remove_geo_file("plots")
```

Files are reprojected to EPSG:4326 (any input CRS), invalid polygons are repaired
per part, and the row `id` column (when unique) or the position becomes the
candidate id; a `name`/`nome`/`label` column becomes the name. A geo file is a
property source named after it, so it is used by `create_feature` only when its
key is in `property_sources` (a warning is logged otherwise). `geo_files` in the
manifest are loaded at startup and a missing or corrupted file stops the harness
with the file path; runtime registrations are in memory only. The whole file is
loaded in memory per process.

## Python API

```python
from semente.features import configure, get_manager

manager = configure(manifest)   # or FeatureManager(types, store, manifest)
f = manager.create("farm", owner_id="u1", attributes={"owner_name": "Ana"},
                   latitude=-16.604, longitude=-49.268)       # or geometry={...}
manager.get(f.id, "u1"); manager.list(owner_id="u1", type="farm")
manager.update(f.id, owner_id="u1", attributes={"herd_size": 10})  # merged; None removes a key
manager.delete(f.id, "u1")
```

`owner_id=None` means no scoping (app code). Geometry is stored as GeoJSON
Polygon/MultiPolygon in lon/lat; CRUD rejects invalid geometry, non-4326 `crs`
members and out-of-range (projected) coordinates instead of repairing them.
Errors: `FeatureValidationError`, `InvalidGeometryError`, `DuplicateFeatureError`,
`FeatureNotFoundError`, `RoiNotFoundError` (all `FeatureError`).

Storage is the `features` table of the project database (`SqlFeatureStore`;
Postgres recommended with several processes) or `InMemoryFeatureStore` for tests.
Duplicate ids are decided by the primary key; concurrent updates of the same
feature from different processes are last-writer-wins. Tools never return full
geometry to the model: only id, type, name, attributes, source, `area_ha`,
geometry type, bbox and vertex count.

## Try it

```bash
cd examples/feature-crud && python demo.py            # geo file in UTM 22S, no LLM
python demo.py --online                               # also calls the real Overpass hook
```
