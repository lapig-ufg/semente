# Features (ROIs)

A **feature** is a region of interest (ROI): a polygon plus the attributes your
app cares about (a farm, a plot, a protected area). The harness owns the CRUD,
storage, validation and the agent tools; you declare the feature types in the
manifest and write **one function**: given a coordinate, return the ROI.

> Unrelated to the manifest `features:` block, which holds framework toggles
> (`tts`, `guardrails`, ...). Feature types live under `feature_types:`.

## 1. Declare feature types

```yaml
property_sources: [plots, osm_landuse, buffer]   # ROI sources in priority order (osm_landuse is the hook of examples/feature-crud)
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
    return None  # TODO: look up the ROI at this point (GeoJSON Polygon/Feature, candidate, list or None)
```

The decorator registers a [property source](property-sources.md) (a `FeatureSource` is the
same thing), validates coordinates and the returned geometry, builds the
candidate (id, name and attributes from a Feature's `id`/`properties`) and maps
failures to `PropertySourceError`. The key must match `[a-z][a-z0-9_]*`; registering a key again
replaces the previous source, including the built-in `buffer`. The hook must be a plain function called positionally as `fn(latitude, longitude)` (keyword-only and async
hooks are rejected) and the decorator needs its parentheses: `@feature_source("key")`. Enable it by listing its key in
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

register_geo_file("plots", "examples/feature-crud/data/plots_utm22s.geojson")   # name: [a-z][a-z0-9_]*
get_geo_file("plots").find_by_point(-16.604, -49.268)   # polygons containing the point
list_geo_files(); remove_geo_file("plots")
```

Files are reprojected to EPSG:4326 (any input CRS), invalid polygons are repaired
per part (neighbouring or overlapping parts of one record are dissolved into one valid geometry), and the row `id` column (when unique) or the position becomes the
candidate id; a `name`/`nome`/`label` column becomes the name. `search_radius_m` is validated (finite, > 0)
but otherwise ignored: only polygons that contain or touch the point match. A geo file is a
property source named after it, so it is used by `create_feature` only when its
key is in `property_sources` (a warning is logged otherwise). `geo_files` in the
manifest are loaded at startup (even without `feature_types`; a file without a CRS must be lon/lat) and a missing or corrupted file stops the harness
with the file path; runtime registrations are in memory only. The whole file is
loaded in memory per process.

## Python API

```python
from semente.features import FeatureManager, InMemoryFeatureStore
from semente.features.model import parse_feature_types

types = parse_feature_types({"farm": {"attributes": {"owner_name": {"type": "str", "required": True},
                                                      "herd_size": {"type": "int", "default": 0}}}})
manager = FeatureManager(types, InMemoryFeatureStore())  # sources: the enabled property sources
f = manager.create("farm", owner_id="u1", id="farm-1", attributes={"owner_name": "Ana"},
                   latitude=-16.604, longitude=-49.268)   # or geometry={...} instead of lat/lon
manager.get(f.id, "u1"); manager.list(owner_id="u1", type="farm")
manager.update(f.id, owner_id="u1", attributes={"herd_size": 10})  # merged into the stored attributes
manager.delete(f.id, "u1")
```

In app code, `configure(manifest)` builds the process-wide manager from the manifest
(`get_manager()` returns it) with the SQL store.

- `id=` is optional (default: a random hex id, at most 64 characters). Reusing an id
  raises `DuplicateFeatureError`, also under concurrent creates.
- Give either `geometry` or **both** `latitude` and `longitude`; latitude without longitude is an error. The optional `source` (only with coordinates) restricts the lookup to that one
source key. The tool only accepts keys in `property_sources` (enabled) or the source configured in
`whatsapp.location_pin`; any other key returns `{"error": ...}` listing the allowed ones, so the model cannot
reach a source you did not enable. `FeatureManager.create(source=...)` in Python is not filtered: it accepts any
registered key, enabled or not; an unregistered key is an error. WhatsApp location pins use it, see
[Channels](/guide/channels#location-pins).
  Coordinates must be numbers within -90..90 / -180..180 (`FeatureValidationError` otherwise).
- In `update`, a `None` attribute value resets it to its default (or leaves an optional attribute
  unset); a required attribute cannot be `None`.
- `owner_id=None` means no scoping (app code only; the agent tools never use it).
- `update` takes `geometry=` but not latitude/longitude. `update(name="")` sets the name to an empty
  string, whereas the `update_feature` tool treats `name=""` as "leave unchanged".
- Limits: `name` at most 200 characters, `str` attribute values at most 1000.
- Whatever `id`, `name` or `properties` a hook returns stay on the candidate (`source_id`, and the
  feature name when you pass none); they do **not** fill the feature's attributes. Pass attributes
  explicitly.

Geometry is stored as GeoJSON Polygon/MultiPolygon in lon/lat. Every geometry, including the one a
source returns, is validated: invalid shapes, non-4326 `crs` members and out-of-range (projected)
coordinates are rejected instead of repaired. A source that returns an invalid geometry counts as having
no result (a warning is logged and the next source is tried); a source that raises `PropertySourceError`
is also skipped, but if no source finds a polygon that error is re-raised instead of `RoiNotFoundError`. Without the `geo` extra (shapely) only structural
checks run: a self-intersecting bow-tie passes and its area is 0. Errors: `FeatureValidationError`,
`InvalidGeometryError`, `DuplicateFeatureError`, `FeatureNotFoundError`, `RoiNotFoundError` (all
`FeatureError`).

Storage is the `features` table of the project database (`SqlFeatureStore`; Postgres recommended with
several processes) or `InMemoryFeatureStore` for tests. Duplicate ids are decided by the primary key;
concurrent updates of the same feature from different processes are last-writer-wins.

## The agent tools

| Tool | Arguments |
|---|---|
| `create_feature` | `feature_type: str`, `name: str = ""`, `attributes_json: str = "{}"`, `latitude: float = None`, `longitude: float = None`, `source: str = ""` |
| `get_feature` | `feature_id: str` |
| `list_features` | `feature_type: str = ""` |
| `update_feature` | `feature_id: str`, `name: str = ""`, `attributes_json: str = "{}"`, `use_geo_input: bool = False` |
| `delete_feature` | `feature_id: str` |

`attributes_json` is a JSON **string** (at most 10000 characters), not an object: some engines reject
object-typed tool schemas. `create_feature` with latitude and longitude resolves the ROI through the sources;
**without** coordinates it uses the geospatial file sent in the same turn (`source` is then `geo_input`);
latitude without longitude is an error. `update_feature` with `use_geo_input=True` replaces the geometry
with that file's polygon. Tools return compact JSON (id, type, name, attributes, source, `area_ha`,
geometry type, bbox, vertex count; never the full geometry) or `{"error": "..."}`; they never raise.

The restriction lives in `feature_tools(manager, allowed_sources=None)`: `allowed_sources` is an optional callable
returning the keys the model may name. `build_agent` passes the enabled sources plus the WhatsApp pin's effective
source (the `Whatsapp(...)` argument over the manifest block). Calling `feature_tools(manager)` yourself, as in
the recipe below, is unrestricted.

Tools scope everything to `run_context.user_id` and **fail closed**: when the channel provides no
`user_id`, every tool returns an error instead of acting on all users' features. Make sure your channel
identifies the user.

### Testing the tools without an LLM

```python
from semente.backends.toolkit import StateContext
from semente.features import FeatureManager, InMemoryFeatureStore, feature_source
from semente.features.model import parse_feature_types
from semente.features.tools import feature_tools

types = parse_feature_types({"farm": {"attributes": {"owner_name": {"type": "str", "required": True}}}})


@feature_source("demo", register=False)
def demo(latitude, longitude):
    d = 0.001
    return {"type": "Polygon", "coordinates": [[[longitude, latitude], [longitude + d, latitude],
                                                [longitude + d, latitude + d], [longitude, latitude + d],
                                                [longitude, latitude]]]}


manager = FeatureManager(types, InMemoryFeatureStore(), sources=lambda: [demo])
tools = {t.name: t for t in feature_tools(manager)}
ctx = StateContext({}, user_id="u1")
print(tools["create_feature"].func(ctx, feature_type="farm", attributes_json='{"owner_name": "Ana"}',
                                   latitude=-16.6, longitude=-49.2))
print(tools["list_features"].func(ctx))
print(tools["list_features"].func(StateContext({}, user_id=None)))  # fails closed

# Simulate the geospatial file sent in the turn: no latitude/longitude, so the file's polygon is used
from semente.tools.types import GeoInput, Input

square = {"type": "Polygon", "coordinates": [[[-49.2, -16.6], [-49.19, -16.6], [-49.19, -16.59],
                                              [-49.2, -16.59], [-49.2, -16.6]]]}
geo = GeoInput(id="plot", geojson={"type": "Feature", "properties": {}, "geometry": square})
ctx_geo = StateContext({}, user_id="u1", run_input=Input(geo=geo))  # what the harness sets for a turn with a file
print(tools["create_feature"].func(ctx_geo, feature_type="farm", attributes_json='{"owner_name": "Bia"}'))
```

Polygons crossing the antimeridian (longitude 180) are not supported: coordinates are not split there, so
validation and areas are only reliable on one side of it (the same limit as the `buffer` source).

## Try it

```bash
cd examples/feature-crud && python demo.py            # geo file in UTM 22S, no LLM
python demo.py --online                               # also calls the real Overpass hook
```
