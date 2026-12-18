"""The only code this app writes for ROIs: given a coordinate, return the polygon (or None).

Real hook: the OpenStreetMap land-use polygon containing the point, via the public Overpass API.
"""

import json
import urllib.error
import urllib.parse
import urllib.request

from semente.features import feature_source
from semente.property_sources import GeometryOrigin, PropertySourceError

OVERPASS_URL = "https://overpass-api.de/api/interpreter"


@feature_source("osm_landuse", origin=GeometryOrigin.OSM_LANDUSE)
def osm_landuse(latitude: float, longitude: float):
    query = f"[out:json][timeout:10]; is_in({latitude},{longitude})->.a; way(pivot.a)[landuse]; out geom;"
    request = urllib.request.Request(OVERPASS_URL, data=urllib.parse.urlencode({"data": query}).encode(),
                                     headers={"User-Agent": "semente-feature-crud-example"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            elements = json.load(response)["elements"]
    except TimeoutError as exc:
        raise PropertySourceError("timeout", "Overpass timed out") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise PropertySourceError("unavailable", f"Overpass unavailable: {exc}") from exc
    for way in elements:
        ring = [[p["lon"], p["lat"]] for p in way.get("geometry", [])]
        if len(ring) >= 4 and ring[0] == ring[-1]:  # first closed way
            return {"type": "Feature", "id": f"way/{way['id']}", "properties": way.get("tags", {}),
                    "geometry": {"type": "Polygon", "coordinates": [ring]}}
    return None
