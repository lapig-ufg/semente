"""Feature CRUD end to end, without an LLM and without mocks.

    cd examples/feature-crud && python demo.py [--online]

Creates a feature from a point inside a geo file written in UTM 22S, reads, lists, updates and deletes
it, shows a point outside every plot, and with --online resolves a point through the real Overpass hook.
"""

import json
import sys
from pathlib import Path

from semente.features import (
    FeatureManager, FeatureValidationError, RoiNotFoundError, configure, get_geo_file,
)
from semente.manifest import Manifest
from semente.property_sources import get_source

import domain  # noqa: F401  (registers the osm_landuse hook)

OWNER = "demo-user"
INSIDE = (-16.604, -49.268)   # inside plot-a, as lat/lon
OUTSIDE = (-16.7, -49.0)      # outside every plot
GOIANIA_PARK = (-16.6786, -49.2539)  # Goiania city center: an OSM land-use polygon, if online


def show(title, value):
    print(f"\n== {title}")
    print(json.dumps(value, indent=2, ensure_ascii=False) if not isinstance(value, str) else value)


def brief(feature):
    return {**feature.summary(), "source_id": feature.source_id}


def main(online: bool) -> int:
    manifest = Manifest.load(Path(__file__).parent / "semente.yaml")
    manager = configure(manifest)
    show("geo files", get_geo_file("plots").info())
    show("what the agent is told", manager.describe())

    created = manager.create("farm", owner_id=OWNER, attributes={"owner_name": "Ana"},
                             latitude=INSIDE[0], longitude=INSIDE[1])
    show("CREATE (point inside plot-a; file is EPSG:31982, geometry stored as lon/lat)", brief(created))
    show("READ", brief(manager.get(created.id, OWNER)))
    show("LIST", [f.id for f in manager.list(owner_id=OWNER)])
    updated = manager.update(created.id, owner_id=OWNER, attributes={"herd_size": 120, "crop": "pasture", "irrigated": True})
    show("UPDATE", brief(updated))
    try:
        manager.update(created.id, owner_id=OWNER, attributes={"herd_size": "many"})
    except FeatureValidationError as exc:
        show("UPDATE with a wrong type is rejected", str(exc))
    manager.delete(created.id, OWNER)
    show("DELETE -> READ again", repr(manager.get(created.id, OWNER)))

    plots_only = FeatureManager(manager.types, manager.store, sources=lambda: [get_geo_file("plots")])
    try:
        plots_only.create("farm", owner_id=OWNER, attributes={"owner_name": "Ana"}, latitude=OUTSIDE[0], longitude=OUTSIDE[1])
    except RoiNotFoundError as exc:
        show("point outside every plot", f"RoiNotFoundError: {exc}")

    status = 0
    if online:
        try:
            online_manager = FeatureManager(manager.types, manager.store, sources=lambda: [get_source("osm_landuse")])
            found = online_manager.create("farm", owner_id=OWNER, attributes={"owner_name": "OSM"},
                                          latitude=GOIANIA_PARK[0], longitude=GOIANIA_PARK[1])
            show("CREATE through the real Overpass hook", brief(found))
            online_manager.delete(found.id, OWNER)
        except Exception as exc:  # network failure or no polygon: report this step only
            show("Overpass hook FAILED", f"{type(exc).__name__}: {exc}")
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main("--online" in sys.argv))
