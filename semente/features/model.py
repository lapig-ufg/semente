"""Feature (ROI) models: a typed, config-driven ``FeatureType`` and the stored ``Feature``."""

from __future__ import annotations

import math
import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

_PY_TYPES = {"str": str, "int": int, "float": float, "bool": bool}
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
MAX_NAME_LENGTH = 200  # feature name
MAX_STR_ATTRIBUTE_LENGTH = 1000  # value of a str attribute


class FeatureError(Exception):
    """Base of every error raised by ``semente.features``."""


class FeatureValidationError(FeatureError, ValueError):
    """The input does not satisfy the feature type or the geometry rules."""


class InvalidGeometryError(FeatureValidationError):
    """The geometry is not a valid lon/lat Polygon or MultiPolygon."""


class DuplicateFeatureError(FeatureError):
    """A feature with this id already exists."""


class FeatureNotFoundError(FeatureError, LookupError):
    """No feature with this id (or it belongs to another owner)."""


class RoiNotFoundError(FeatureError):
    """No enabled source returned a polygon at the point."""


def _check_name(kind: str, name: Any) -> str:
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise ValueError(f"{kind} name {name!r} must match [a-z][a-z0-9_]*")
    return name


class AttributeSpec(BaseModel):
    """One custom attribute of a feature type. Strict: no coercion (an int is accepted as float)."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["str", "int", "float", "bool"] = "str"
    description: str = ""
    required: bool = False
    default: Any = None
    choices: Optional[list[Any]] = None

    @model_validator(mode="after")
    def _check_config(self) -> "AttributeSpec":
        if self.choices is not None and not self.choices:
            raise ValueError("choices cannot be empty")
        if self.required and self.default is not None:
            raise ValueError("an attribute cannot be required and have a default")
        for label, values in (("default", [self.default] if self.default is not None else []),
                              ("choices", self.choices or [])):
            for value in values:
                problem = self.check("value", value, _skip_choices=True)
                if problem:
                    raise ValueError(f"{label}: {problem}")
        if self.default is not None and self.choices and self.default not in self.choices:
            raise ValueError(f"default {self.default!r} is not one of the choices")
        return self

    def check(self, name: str, value: Any, _skip_choices: bool = False) -> Optional[str]:
        """None when ``value`` is valid, else a human message."""
        ok = isinstance(value, _PY_TYPES[self.type])
        if self.type in ("int", "float") and isinstance(value, bool):
            ok = False
        if self.type == "float" and isinstance(value, int) and not isinstance(value, bool):
            ok = True
        if ok and self.type == "float" and not math.isfinite(value):
            return f"{name} must be a finite float, got {value!r}"
        if not ok:
            return f"{name} must be {self.type}, got {type(value).__name__} {value!r}"
        if self.type == "str" and len(value) > MAX_STR_ATTRIBUTE_LENGTH:
            return f"{name} must be at most {MAX_STR_ATTRIBUTE_LENGTH} characters, got {len(value)}"
        if self.choices and not _skip_choices and value not in self.choices:
            return f"{name} must be one of {'|'.join(map(str, self.choices))}, got {value!r}"
        return None

    def describe(self, name: str) -> str:
        """``herd_size: int, default 0 — Head of cattle`` / ``crop: str, one of soy|corn``."""
        parts = [self.type]
        if self.required:
            parts.append("required")
        if self.default is not None:
            parts.append(f"default {self.default}")
        if self.choices:
            parts.append("one of " + "|".join(map(str, self.choices)))
        text = f"{name}: {', '.join(parts)}"
        return f"{text} — {self.description}" if self.description else text


class FeatureType(BaseModel):
    """A custom feature interface: name, description and typed attributes (declared in the manifest)."""

    model_config = ConfigDict(extra="forbid")

    name: str
    description: str = ""
    attributes: dict[str, AttributeSpec] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _valid_name(cls, value: str) -> str:
        return _check_name("feature type", value)

    @field_validator("attributes", mode="before")
    @classmethod
    def _shorthand(cls, value: Any) -> Any:
        """``herd_size: int`` is shorthand for ``{type: int}``."""
        if not isinstance(value, dict):
            return value
        return {_check_name("attribute", k): ({"type": v} if isinstance(v, str) else v) for k, v in value.items()}

    def validate_attributes(self, values: Optional[dict]) -> dict:
        """Full validation (unknown keys, required, types, choices); returns values with defaults filled.

        Raises:
            FeatureValidationError: listing every problem.
        """
        if values is not None and not isinstance(values, dict):
            raise FeatureValidationError(f"{self.name}: attributes must be a mapping, got {type(values).__name__}")
        values = dict(values or {})
        problems = []
        unknown = sorted(set(values) - set(self.attributes))
        if unknown:
            allowed = ", ".join(self.attributes) or "none"
            problems.append(f"unknown attribute(s) {', '.join(unknown)} (allowed: {allowed})")
        result = {}
        for name, spec in self.attributes.items():
            if values.get(name) is None:
                if spec.required:
                    problems.append(f"{name} is required")
                elif spec.default is not None:
                    result[name] = spec.default
                continue
            problem = spec.check(name, values[name])
            if problem:
                problems.append(problem)
            else:
                result[name] = values[name]
        if problems:
            raise FeatureValidationError(f"{self.name}: " + "; ".join(problems))
        return result

    def describe(self) -> str:
        """One prompt line: ``- farm: A rural property. Attributes: a: str, required — ...; b: int.``"""
        text = f"- {self.name}: {self.description.rstrip('.')}." if self.description else f"- {self.name}."
        if self.attributes:
            text += " Attributes: " + "; ".join(s.describe(n) for n, s in self.attributes.items()) + "."
        return text


class Feature(BaseModel):
    """A stored region of interest. ``geometry`` is GeoJSON Polygon/MultiPolygon in EPSG:4326."""

    id: str
    type: str
    geometry: dict
    owner_id: Optional[str] = None
    name: Optional[str] = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    source: Optional[str] = None  # source key, "geo_input" or "manual"
    source_id: Optional[str] = None
    area_ha: Optional[float] = None
    created_at: str
    updated_at: str

    def summary(self) -> dict:
        """Compact, model-facing view: no coordinates, only geometry type, bbox and vertex count."""
        from semente.features.geometry import bbox, vertex_count

        return {
            "id": self.id, "type": self.type, "name": self.name, "attributes": self.attributes,
            "source": self.source, "area_ha": self.area_ha, "geometry_type": self.geometry.get("type"),
            "bbox": bbox(self.geometry), "vertices": vertex_count(self.geometry),
            "created_at": self.created_at, "updated_at": self.updated_at,
        }


def parse_feature_types(raw: Any) -> dict[str, FeatureType]:
    """``feature_types`` manifest block -> ``{name: FeatureType}``; ValueError with the offending path."""
    if raw is None or raw == {}:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"feature_types must be a mapping of name -> definition, got {raw!r}")
    types = {}
    for name, definition in raw.items():
        if definition is None:
            definition = {}
        if not isinstance(definition, dict):
            raise ValueError(f"feature_types.{name}: must be a mapping, got {definition!r}")
        try:
            types[name] = FeatureType(name=name, **definition)
        except (ValidationError, ValueError, TypeError) as exc:
            detail = "\n".join(l for l in str(exc).splitlines() if not l.lstrip().startswith("For further information"))
            raise ValueError(f"feature_types.{name}: {detail}") from exc
    return types
