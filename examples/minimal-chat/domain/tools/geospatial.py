"""Geospatial example tools."""

import json

from semente import tool
from semente.logging import log_info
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

    log_info(f"GeoInput id={geo.id} source={geo.source}", center=True)
    payload = json.dumps(geo.geojson, indent=2, ensure_ascii=False)
    log_info(f"{payload[:20]} ... {payload[-20:]}")
    return f"GeoJSON for '{geo.id}' printed to the terminal."
