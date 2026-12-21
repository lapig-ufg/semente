# Domain API

The **Domain API** is the stable surface a Semente app imports from. It is
**engine-free**: a domain never imports the underlying agent framework (Agno).
Semente is the only module that touches the engine.

## Imports

```python
from semente import tool, ToolResult, Image, Video, File, Audio, GeoInput, Input, Calculator
from semente.context import Context as RunContext
from semente.logging import log_debug, log_info, log_warning, log_error
from semente.knowledge import Knowledge, GeminiEmbedder, PgVector, ChromaDb, RecursiveChunking, Distance
from semente.skills import load_skills
from semente.domain import DomainSpec
```

## `tool` — declare a tool

```python
from semente import tool

@tool(description="Echo the given message back to the user.")
def echo(message: str) -> str:
    return f"Echo: {message}"
```

Supports the same kwargs as the engine's decorator (`description=`,
`tool_hooks=`). Tool descriptions can come from the prompts loader:

```python
from semente.configs.prompts import get_tool_description

@tool(description=get_tool_description("weather_tools", "get_temperature_forecast"))
def get_temperature_forecast(run_context: RunContext, feature_id: str) -> ToolResult:
    ...
```

## `Context` — the run context

A structural Protocol. The engine injects its own context object, which
satisfies it by duck typing — no wrapping, no conversion cost.

```python
from semente.context import Context as RunContext

def get_tools(run_context: RunContext):
    state = run_context.session_state
    ...
```

Available attributes: `session_state`, `user_id`, `messages`, and `input`.

`run_context.input` is the complete run input for every tool:

```python
@dataclass
class Input:
    input: str                       # cleaned/consolidated user text
    images: list[Image]
    videos: list[Video]
    audios: list[Audio]
    files: list[File]                # non-geospatial attachments only
    geo: GeoInput | None             # one GeoInput per run for now
```

Tools can also declare a reserved `run_input: Input` parameter to receive the
same object directly; it is hidden from the model schema, like `files` and
`run_context`.

## `GeoInput`

Uploaded geospatial files (`.zip`/`.rar`, `.kmz`, `.kml`, `.gpkg`, `.geojson`)
and GeoJSON pasted into the message are normalized into a `GeoInput`.
Shapefiles must be sent inside a `.zip`/`.rar` together with their sidecars
(`.shx`, `.dbf`, `.prj`, `.cpg`); a standalone `.shp` returns a user-facing
error.

```python
from semente import GeoInput

def register_property(run_input: Input):
    geo: GeoInput | None = run_input.geo
    if geo is None:
        return "No geospatial input in this message."
    return f"Processing {geo.id}: {geo.geojson['type']}"
```

The user text carries an identifier such as `<geo_input id="shape"/>`.
`GeoInput.geojson` preserves layer topology: one layer becomes a `Polygon` or
`MultiPolygon`; several layers become a `GeometryCollection` of per-layer
`MultiPolygon`s. Feature properties keep layer names, polygon counts, and
polygon labels.

## `ToolResult` and media types

```python
from semente import ToolResult, Image, Video, File, Audio

return ToolResult(
    content="Map generated",
    images=[Image(content=png_bytes)],
    videos=[Video(content=mp4_bytes, mime_type="video/mp4", format="mp4")],
    files=[File(content=pdf_bytes, mime_type="application/pdf")],
)
```

## `load_skills`

```python
from semente.skills import load_skills

skills = load_skills("domain/skills/my_skill")  # None if invalid/absent
```

## `Calculator`

```python
from semente import Calculator

Calculator(exclude_tools=["is_prime", "factorial"])
```

## Logging

```python
from semente.logging import log_debug, log_info, log_warning, log_error
```

Every line starts with the time and a color-coded level label (`DEBUG`,
`INFO`, `WARNING`, `ERROR`); extra lines of a multi-line message are indented
under it. Pass `center=True` to center the message between `=` characters
(`symbol` overrides the filler, e.g. `symbol="*"`):

```python
log_info("Generating speech", center=True)
# 14:02:11 INFO     ============ Generating speech ============
```

Colors are enabled on a TTY; set `FORCE_COLOR=1` (or `SEMENTE_LOG_COLOR=1`) to
force them, `NO_COLOR` to disable. `logs/errors.log` always keeps full
timestamps and no ANSI codes.

## Property sources

```python
from semente.property_sources import (
    PropertySource, PropertySourceError, PropertyCandidate,
    register_source, enabled_sources,
)
```

An engine-free contract for where candidate property boundaries come from
(a registry, a land-use map, an approximate circle). See
[Property sources](property-sources.md).

## Features

```python
from semente.features import feature_source, register_geo_file, get_manager
```

Generic CRUD of features (ROIs) with config-declared attributes; you write only
the `@feature_source` hook. See [Features](features.md).

## The guarantee

No `domain/` or `examples/` module may import the engine directly. This is a
review rule (the old `check_domain_purity.sh` script was removed); the
engine-free surface is what keeps the same domain portable across backends.

Level 1 of the abstraction is complete: `tools`, context, media, knowledge,
and skills are all engine-neutral (native types or plain functions every
backend adapts). What differs between engines today is internal to each
backend — see [Engines](engines.md) for the capability matrix and
`semente/backends/bare/DECISIONS.md` for the design record behind the
framework-free `bare` backend.
