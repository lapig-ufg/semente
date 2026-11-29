"""Engine-neutral media and tool-result types.

Semente-native dataclasses that mirror the engine's shapes. Domains construct
these; the backend adapters convert them to the engine's equivalents at the
boundary. Field names intentionally match the engine's so conversion is a
field-by-field copy.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional, Union


@dataclass
class Image:
    url: Optional[str] = None
    filepath: Optional[Union[Path, str]] = None
    content: Optional[bytes] = None
    id: Optional[str] = None
    format: Optional[str] = None
    mime_type: Optional[str] = None
    detail: Optional[str] = None
    original_prompt: Optional[str] = None
    revised_prompt: Optional[str] = None
    alt_text: Optional[str] = None


@dataclass
class Video:
    url: Optional[str] = None
    filepath: Optional[Union[Path, str]] = None
    content: Optional[bytes] = None
    id: Optional[str] = None
    format: Optional[str] = None
    mime_type: Optional[str] = None
    duration: Optional[float] = None
    width: Optional[int] = None
    height: Optional[int] = None
    fps: Optional[float] = None


@dataclass
class File:
    id: Optional[str] = None
    url: Optional[str] = None
    filepath: Optional[Union[Path, str]] = None
    content: Optional[bytes] = None
    mime_type: Optional[str] = None
    file_type: Optional[str] = None
    filename: Optional[str] = None
    size: Optional[int] = None
    format: Optional[str] = None
    name: Optional[str] = None


def _count_geojson_polygons(geometry: Any) -> int:
    """Count the polygonal parts of a GeoJSON geometry (recursively)."""
    if not isinstance(geometry, dict):
        return 0
    geometry_type = geometry.get("type")
    if geometry_type == "Polygon":
        return 1
    if geometry_type == "MultiPolygon":
        return len(geometry.get("coordinates") or [])
    if geometry_type == "GeometryCollection":
        return sum(
            _count_geojson_polygons(child)
            for child in geometry.get("geometries") or []
        )
    return 0


@dataclass
class GeoInput:
    """One geospatial input, normalized to a GeoJSON object.

    ``geojson`` is the parsed GeoJSON object (normally a
    ``FeatureCollection``). ``id`` is the identifier the model sees in the
    ``<geo_input id="..."/>`` marker: the uploaded file's stem, or
    ``"geojson"`` for GeoJSON pasted straight into the message.
    """

    id: str
    geojson: dict[str, Any]
    source: str = "file"
    filename: Optional[str] = None
    content: Optional[bytes] = None

    @property
    def features(self) -> list[dict]:
        """The GeoJSON features, or a single synthetic feature for a raw geometry."""
        obj = self.geojson or {}
        if not isinstance(obj, dict):
            return []
        if obj.get("type") == "FeatureCollection":
            return [f for f in (obj.get("features") or []) if isinstance(f, dict)]
        if obj.get("type") == "Feature":
            return [obj]
        if obj.get("type") in _GEOMETRY_TYPES:
            return [{"type": "Feature", "properties": {}, "geometry": obj}]
        return []

    @property
    def geometry_types(self) -> list[str]:
        """Every geometry type present, recursively expanding GeometryCollections."""
        found: list[str] = []

        def visit(geometry: Any) -> None:
            if not isinstance(geometry, dict):
                return
            geometry_type = geometry.get("type")
            if geometry_type == "GeometryCollection":
                for child in geometry.get("geometries") or []:
                    visit(child)
            elif geometry_type in _GEOMETRY_TYPES:
                found.append(geometry_type)

        for feature in self.features:
            visit(feature.get("geometry"))
        return found

    def summary(self) -> dict:
        """A compact, model-facing summary of this input."""
        obj = self.geojson if isinstance(self.geojson, dict) else {}
        layers: list[str] = []
        polygons = 0
        for feature in self.features:
            properties = feature.get("properties") or {}
            if not isinstance(properties, dict):
                continue
            if properties.get("layer"):
                layers.append(str(properties["layer"]))
            for layer_name in properties.get("layer_names") or []:
                layers.append(str(layer_name))
            counted_from_properties = False
            count = properties.get("polygon_count")
            if isinstance(count, int):
                polygons += count
                counted_from_properties = True
            counts = properties.get("polygon_counts") or []
            if isinstance(counts, list):
                polygons += sum(c for c in counts if isinstance(c, int))
                counted_from_properties = True
            if not counted_from_properties:
                polygons += _count_geojson_polygons(feature.get("geometry"))
        return {
            "id": self.id,
            "source": self.source,
            "filename": self.filename,
            "type": obj.get("type"),
            "features": len(self.features),
            "layers": layers,
            "polygons": polygons,
            "geometries": self.geometry_types,
        }

    def to_file(self) -> "File":
        """A normalized GeoJSON ``File`` for tools that still expect ``files``."""
        payload = json.dumps(self.geojson, ensure_ascii=False).encode("utf-8")
        return File(
            content=self.content or payload,
            mime_type="application/json",
            name=f"{self.id}.geojson",
            format="geojson",
        )


_GEOMETRY_TYPES = {
    "Point",
    "MultiPoint",
    "LineString",
    "MultiLineString",
    "Polygon",
    "MultiPolygon",
}


@dataclass
class Input:
    """The complete run input handed to every tool.

    ``input`` is the consolidated user text (media already described and
    geospatial payloads replaced by identifiers). ``files`` contains only
    non-geospatial attachments; geospatial data lives in ``geo``.
    """

    input: Any = None
    images: list = field(default_factory=list)
    videos: list = field(default_factory=list)
    audios: list = field(default_factory=list)
    files: list = field(default_factory=list)
    geo: Optional[GeoInput] = None


@dataclass
class Audio:
    url: Optional[str] = None
    filepath: Optional[Union[Path, str]] = None
    content: Optional[bytes] = None
    id: Optional[str] = None
    format: Optional[str] = None
    mime_type: Optional[str] = None
    duration: Optional[float] = None
    sample_rate: Optional[int] = None
    channels: Optional[int] = None
    transcript: Optional[str] = None
    ext: Optional[str] = None


@dataclass
class ToolResult:
    """Result from a domain tool, possibly carrying media artifacts."""

    content: str
    images: Optional[list[Image]] = None
    videos: Optional[list[Video]] = None
    audios: Optional[list[Audio]] = None
    files: Optional[list[File]] = None


@dataclass
class Tool:
    """A Semente-native tool: the raw function plus its declaration metadata.

    Engine-neutral — backends convert this to their own tool type (agno
    ``Function``, ADK function, Gemini ``FunctionDeclaration``). ``__call__``
    delegates to the raw function so a decorated tool can still be invoked
    directly in tests.
    """

    name: str
    func: Callable
    description: str = ""
    tool_hooks: list[Callable] = field(default_factory=list)

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self.func(*args, **kwargs)
