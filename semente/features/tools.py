"""Agent tools for feature CRUD. Arguments are scalars only (attributes travel as a JSON string)
because some engines reject object-typed tool schemas without properties."""

from __future__ import annotations

import json
from typing import Callable, Optional

from semente.configs.prompts import get_tool_description
from semente.features.geometry import geometry_from_geo_input
from semente.features.manager import FeatureManager
from semente.features.model import FeatureError, FeatureValidationError
from semente.property_sources import PropertySourceError
from semente.tools import Tool, tool


def _json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False)


def _guarded(call: Callable[[], dict]) -> str:
    """Runs ``call`` and returns its JSON; known errors become ``{"error": ...}`` for the model."""
    try:
        return _json(call())
    except (FeatureError, PropertySourceError, ValueError) as exc:  # includes bad JSON and invalid coordinates
        return _json({"error": str(exc)})


def _attributes(attributes_json: str) -> dict:
    try:
        value = json.loads(attributes_json or "{}")
    except json.JSONDecodeError as exc:
        raise FeatureValidationError(f"attributes_json is not valid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise FeatureValidationError("attributes_json must be a JSON object")
    return value


def _geo_geometry(run_context) -> dict:
    geo = getattr(getattr(run_context, "input", None), "geo", None)
    if geo is None:
        raise FeatureValidationError("give latitude/longitude or send a geospatial file")
    return geometry_from_geo_input(geo.geojson)


def feature_tools(manager: FeatureManager) -> list[Tool]:
    """The five CRUD tools bound to ``manager``; the owner is always the calling user."""

    @tool(description=get_tool_description("feature_tools", "create_feature"))
    def create_feature(run_context, feature_type: str, name: str = "", attributes_json: str = "{}",
                       latitude: Optional[float] = None, longitude: Optional[float] = None) -> str:
        def run():
            location = ({"latitude": latitude, "longitude": longitude}
                         if latitude is not None or longitude is not None
                         else {"geometry": _geo_geometry(run_context), "source": "geo_input"})
            feature = manager.create(feature_type, owner_id=run_context.user_id, name=name or None,
                                     attributes=_attributes(attributes_json), **location)
            return {"feature": feature.summary()}
        return _guarded(run)

    @tool(description=get_tool_description("feature_tools", "get_feature"))
    def get_feature(run_context, feature_id: str) -> str:
        def run():
            feature = manager.get(feature_id, run_context.user_id)
            return {"feature": feature.summary()} if feature else {"error": f"feature {feature_id!r} not found"}
        return _guarded(run)

    @tool(description=get_tool_description("feature_tools", "list_features"))
    def list_features(run_context, feature_type: str = "") -> str:
        def run():
            features = manager.list(owner_id=run_context.user_id, type=feature_type or None)
            return {"count": len(features), "features": [f.summary() for f in features]}
        return _guarded(run)

    @tool(description=get_tool_description("feature_tools", "update_feature"))
    def update_feature(run_context, feature_id: str, name: str = "", attributes_json: str = "{}",
                       use_geo_input: bool = False) -> str:
        def run():
            geometry = _geo_geometry(run_context) if use_geo_input else None
            feature = manager.update(feature_id, owner_id=run_context.user_id, name=name or None,
                                     attributes=_attributes(attributes_json), geometry=geometry)
            return {"feature": feature.summary()}
        return _guarded(run)

    @tool(description=get_tool_description("feature_tools", "delete_feature"))
    def delete_feature(run_context, feature_id: str) -> str:
        def run():
            manager.delete(feature_id, run_context.user_id)
            return {"deleted": feature_id}
        return _guarded(run)

    return [create_feature, get_feature, list_features, update_feature, delete_feature]
