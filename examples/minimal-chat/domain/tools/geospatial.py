"""Geospatial example tools."""

import json

from semente import tool
from semente.context import Context as RunContext


@tool(
    description=(
        "Prints the GeoJSON of the current run's GeoInput to the server "
        "terminal. Use this when the user asks to print, show, inspect or "
        "debug the GeoJSON/geospatial input."
    )
)
def print_geojson(run_context: RunContext) -> str:
    """Print the current GeoInput GeoJSON to the terminal for inspection."""
    geo = run_context.input.geo
    if geo is None:
        return "No GeoInput was found for this run."

    print(
        f"=== GeoInput id={geo.id} source={geo.source} "
        f"filename={geo.filename} ===",
        flush=True,
    )
    print(json.dumps(geo.geojson, indent=2, ensure_ascii=False), flush=True)
    return f"GeoJSON for '{geo.id}' printed to the terminal."
