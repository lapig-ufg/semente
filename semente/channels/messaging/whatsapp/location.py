"""Configurable handling of WhatsApp location pins (engine-free).

By default a pin becomes the fixed text "I want to register my property at
coordinates ...". With ``whatsapp.location_pin`` (manifest) or the
``Whatsapp(location_source=..., location_feature_type=...)`` parameters, the
pin becomes an instruction to the agent to call ``create_feature`` with that
feature type, the coordinates and that ``FeatureSource``. The agent flow keeps
the harness pipeline (terms, onboarding gates, guardrails, history) intact.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from semente.configs.prompts import get_hook_text
from semente.logging import log_info, log_warning
from semente.property_sources import enabled_keys, registered_keys


@dataclass(frozen=True)
class LocationPin:
    """What a location pin registers: the FeatureSource key and the feature type."""

    source: str
    feature_type: str
    feature_description: str = ""


def resolve_location_pin(
    source: Optional[str], feature_type: Optional[str], manifest: Any
) -> Optional[LocationPin]:
    """Validate the pin configuration; None means the default behavior.

    ``source`` / ``feature_type`` are the already merged values (constructor
    argument over manifest). With ``manifest=None`` (router built without
    ``build_app``) feature types cannot be checked, so ``feature_type`` must be
    given explicitly.

    Raises:
        ValueError: unregistered source, no ``feature_types``, or a missing,
            ambiguous or unknown feature type.
    """
    if not source:
        return None
    registered = registered_keys()
    if source not in registered:
        raise ValueError(
            f"whatsapp.location_pin.source {source!r} is not a registered FeatureSource "
            f"(registered: {', '.join(registered) or 'none'}). Register it with "
            f"@feature_source({source!r}) in your domain or under geo_files."
        )
    types = dict(getattr(manifest, "feature_types", None) or {}) if manifest is not None else None
    if types is None:
        if not feature_type:
            raise ValueError(
                "whatsapp.location_pin requires an explicit feature_type when there is no manifest"
            )
        description = ""
    else:
        if not types:
            raise ValueError("whatsapp.location_pin requires feature_types in semente.yaml")
        if not feature_type:
            if len(types) != 1:
                raise ValueError(
                    "whatsapp.location_pin.feature_type is required: "
                    f"{len(types)} feature types are declared ({', '.join(types)})"
                )
            feature_type = next(iter(types))
        elif feature_type not in types:
            raise ValueError(
                f"whatsapp.location_pin.feature_type {feature_type!r} is not a declared feature type "
                f"(declared: {', '.join(types)})"
            )
        description = str((types[feature_type] or {}).get("description") or "")
        if source not in enabled_keys(manifest):
            log_warning(
                f"whatsapp location pin: source {source!r} is registered but not enabled in "
                "property_sources; the pin still queries it explicitly"
            )
    log_info(f"whatsapp location pin: source={source} feature_type={feature_type}")
    return LocationPin(source=source, feature_type=feature_type, feature_description=description)


def location_text(latitude: Any, longitude: Any, pin: Optional[LocationPin]) -> str:
    """The user-turn text for a location pin (texts live in hooks.yml, group ``whatsapp``)."""
    if pin is None:
        return get_hook_text("whatsapp", "location_pin_default").format(
            latitude=latitude, longitude=longitude
        )
    return get_hook_text("whatsapp", "location_pin_feature").format(
        latitude=latitude,
        longitude=longitude,
        feature_type=pin.feature_type,
        feature_description=pin.feature_description,
        source=pin.source,
    )
