"""Configurable handling of WhatsApp location pins (engine-free).

By default a pin becomes the fixed text "I want to register my property at
coordinates ...". With ``whatsapp.location_pin`` (manifest) or the
``Whatsapp(location_source=..., location_feature_type=...)`` parameters, the
pin becomes an instruction to the agent to call ``create_feature`` with that
feature type, the coordinates and that ``FeatureSource``. The agent flow keeps
the harness pipeline (terms, onboarding gates, guardrails, history) intact.
"""

from __future__ import annotations

import string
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


_PLACEHOLDERS = {
    "location_pin_default": ("latitude", "longitude"),
    "location_pin_feature": ("latitude", "longitude", "feature_type", "feature_description", "source"),
}


def validate_location_texts() -> None:
    """Fail at startup (not when the first pin arrives) if a pin template cannot be formatted.

    Raises:
        ValueError: a ``whatsapp.location_pin_*`` text in ``hooks.yml`` uses an unknown placeholder or is
            not valid ``str.format`` syntax; the message lists the valid placeholders.
    """
    for key, valid in _PLACEHOLDERS.items():
        template = get_hook_text("whatsapp", key)
        try:
            fields = [name for _, name, _, _ in string.Formatter().parse(template) if name is not None]
            unknown = sorted({f or "{}" for f in fields if f not in valid})
            if not unknown:
                # Dummies have the real types (numbers for the coordinates), so format specs such as
                # {latitude:.4f} are checked the way they will run.
                template.format(**{n: 0.0 if n in ("latitude", "longitude") else "x" for n in valid})
        except (ValueError, IndexError, KeyError, AttributeError) as exc:
            raise ValueError(
                f"hooks.yml whatsapp.{key} is not a valid template ({exc}); "
                f"valid placeholders: {', '.join(valid)}"
            ) from exc
        if unknown:
            raise ValueError(
                f"hooks.yml whatsapp.{key} uses unknown or positional placeholder(s) {', '.join(unknown)}; "
                f"valid placeholders: {', '.join(valid)}"
            )


def location_text(latitude: Any, longitude: Any, pin: Optional[LocationPin]) -> str:
    """The user-turn text for a location pin (texts live in hooks.yml, group ``whatsapp``)."""
    if pin is None:
        return get_hook_text("whatsapp", "location_pin_default").format(
            latitude=latitude, longitude=longitude
        )
    text = get_hook_text("whatsapp", "location_pin_feature").format(
        latitude=latitude,
        longitude=longitude,
        feature_type=pin.feature_type,
        feature_description=pin.feature_description,
        source=pin.source,
    )
    # No description: drop the empty "()" the default template would otherwise leave behind.
    return text if pin.feature_description else text.replace(" ()", "")
