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


MAX_ATTRIBUTES_JSON = 10_000


def _json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False)


def _guarded(call: Callable[[], dict]) -> str:
    """Runs ``call`` and returns its JSON; known errors become ``{"error": ...}`` for the model."""
    try:
        return _json(call())
    except (FeatureError, PropertySourceError, ValueError, TypeError) as exc:  # bad JSON, wrong argument types
        return _json({"error": str(exc)})


def _owner(run_context) -> str:
    """The calling user; tools fail closed without one instead of acting on every user's features."""
    user_id = getattr(run_context, "user_id", None)
    if not user_id:
        raise FeatureValidationError("no user_id in this run: the channel must identify the user to use features")
    return user_id


def _id(feature_id) -> str:
    if not isinstance(feature_id, str):
        raise FeatureValidationError(f"feature_id must be a string, got {type(feature_id).__name__}")
    return feature_id


def _attributes(attributes_json: str) -> dict:
    if not isinstance(attributes_json, str):
        raise FeatureValidationError("attributes_json must be a string containing a JSON object")
    if len(attributes_json) > MAX_ATTRIBUTES_JSON:
        raise FeatureValidationError(f"attributes_json must be at most {MAX_ATTRIBUTES_JSON} characters")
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


def feature_tools(manager: FeatureManager, allowed_sources: Optional[Callable[[], list[str]]] = None) -> list[Tool]:
    """The five CRUD tools bound to ``manager``; the owner is always the calling user.

    ``allowed_sources`` returns the source keys the model may name in ``create_feature(source=...)``; a key
    outside it is an error for the model. ``None`` means unrestricted (the Python API of the manager always is).
    """

    def check_source(source: str) -> None:
        if source and allowed_sources is not None:
            allowed = list(allowed_sources())
            if source not in allowed:
                raise FeatureValidationError(
                    f"source {source!r} is not allowed (allowed: {', '.join(allowed) or 'none'})")

    @tool(description=get_tool_description("feature_tools", "create_feature"))
    def create_feature(run_context, feature_type: str, name: str = "", attributes_json: str = "{}",
                       latitude: Optional[float] = None, longitude: Optional[float] = None,
                       source: str = "") -> str:
        def run():
            if latitude is not None or longitude is not None:
                check_source(source)
            location = ({"latitude": latitude, "longitude": longitude, "source": source or None}
                         if latitude is not None or longitude is not None
                         else {"geometry": _geo_geometry(run_context), "source": "geo_input"})
            feature = manager.create(feature_type, owner_id=_owner(run_context), name=name or None,
                                     attributes=_attributes(attributes_json), **location)
            return {"feature": feature.summary()}
        return _guarded(run)

    @tool(description=get_tool_description("feature_tools", "get_feature"))
    def get_feature(run_context, feature_id: str) -> str:
        def run():
            feature = manager.get(_id(feature_id), _owner(run_context))
            return {"feature": feature.summary()} if feature else {"error": f"feature {feature_id!r} not found"}
        return _guarded(run)

    @tool(description=get_tool_description("feature_tools", "list_features"))
    def list_features(run_context, feature_type: str = "") -> str:
        def run():
            features = manager.list(owner_id=_owner(run_context), type=feature_type or None)
            return {"count": len(features), "features": [f.summary() for f in features]}
        return _guarded(run)

    @tool(description=get_tool_description("feature_tools", "update_feature"))
    def update_feature(run_context, feature_id: str, name: str = "", attributes_json: str = "{}",
                       use_geo_input: bool = False) -> str:
        def run():
            geometry = _geo_geometry(run_context) if use_geo_input else None
            feature = manager.update(_id(feature_id), owner_id=_owner(run_context), name=name or None,
                                     attributes=_attributes(attributes_json), geometry=geometry)
            return {"feature": feature.summary()}
        return _guarded(run)

    @tool(description=get_tool_description("feature_tools", "delete_feature"))
    def delete_feature(run_context, feature_id: str) -> str:
        def run():
            manager.delete(_id(feature_id), _owner(run_context))
            return {"deleted": feature_id}
        return _guarded(run)

    return [create_feature, get_feature, list_features, update_feature, delete_feature]
