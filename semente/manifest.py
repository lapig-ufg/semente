"""App manifest — parsed ``semente.yaml``.

Kept in its own module (not in build.py) to avoid a circular import: the
workflow builder needs it, and build.py imports the workflow builder.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from pydantic import BaseModel, Field
from semente.logging import log_debug, log_info, log_warning


def _feature_summary(features: dict) -> str:
    """One-line ``key=on|off`` inventory of the manifest feature toggles."""
    parts = []
    for key in sorted(features):
        value = features[key]
        if hasattr(value, "enable"):
            enabled = bool(value.enable)
        elif isinstance(value, dict):
            enabled = bool(value.get("enable", True))
        else:
            enabled = bool(value)
        parts.append(f"{key}={'on' if enabled else 'off'}")
    return " ".join(parts) or "none"

class FeedbackConfig(BaseModel):
    enable: bool = Field(default=True)
    window_size: int = Field(default=5, ge=1)


class TermsConfig(BaseModel):
    """``features.terms-acceptance`` — the onboarding terms gate.

    Attributes:
        enable: Whether the terms gate runs. Off by default: a domain-neutral
            framework cannot assume the app has terms to accept.
        file: Path to the reference terms text (Markdown/plain text), resolved
            relative to the manifest. Required when ``enable`` is true.
        url: Optional public link to the terms, sent verbatim in the first
            message. When empty, the agent asks for consent without a link.
    """

    enable: bool = Field(default=False)
    file: str = Field(default="")
    url: str = Field(default="")


def _parse_property_sources(value: Any) -> list[str]:
    """None/empty -> [], a string -> one key, a list of strings as is; otherwise ValueError."""
    if isinstance(value, str):
        return [value] if value.strip() else []
    if value is None or value == []:
        return []
    if isinstance(value, list) and all(isinstance(key, str) for key in value):
        return list(value)
    raise ValueError(f"property_sources must be a string or a list of strings, got {value!r}")


def _parse_geo_files(value: Any) -> dict[str, str]:
    """None/empty -> {}; a mapping of name -> path (strings) as is; otherwise ValueError."""
    if not value:
        return {}
    if isinstance(value, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
        return dict(value)
    raise ValueError(f"geo_files must be a mapping of name -> file path, got {value!r}")


@dataclass
class Manifest:
    """Parsed ``semente.yaml`` — app-level configuration."""

    name: str
    language: str = "en"
    domain_module: str = "domain"
    prompts_dir: str | None = None
    engine: str | None = None  # None -> SEMENTE_ENGINE env var -> "agno"
    channels: list[str] = field(default_factory=lambda: ["streamlit"])
    features: dict[str, Any] = field(default_factory=dict)
    models: dict[str, Any] = field(default_factory=dict)
    # Optional Agent Card details for the ``a2a`` channel: ``description``,
    # ``version`` and ``skills`` (list of {id, name, description, tags, examples}).
    a2a: dict[str, Any] = field(default_factory=dict)
    # Enabled property source keys (see semente.property_sources).
    property_sources: list[str] = field(default_factory=list)
    # Custom feature (ROI) interfaces, name -> {description, attributes}; validated at load
    # (see semente.features). Not the same as the ``features`` toggles above.
    feature_types: dict[str, Any] = field(default_factory=dict)
    # Geo files registered as global feature sources, name -> path relative to the manifest.
    geo_files: dict[str, str] = field(default_factory=dict)
    # Directory the manifest was loaded from (not serialized); used to resolve
    # relative paths such as ``features.terms-acceptance.file``.
    source_dir: Path | None = field(default=None, compare=False, repr=False)

    @classmethod
    def load(cls, path: str | Path) -> "Manifest":
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        features_data = data.get("features", {})
        # Legacy alias: the old hard-wired PII stage was features.pii_guardrail
        # and became the pluggable features.guardrails. Normalized here so the
        # rest of the code (and to_dict) sees a single key.
        if "pii_guardrail" in features_data:
            log_warning("features.pii_guardrail is deprecated; rename it to features.guardrails")
            if "guardrails" not in features_data:
                features_data["guardrails"] = features_data.pop("pii_guardrail")
            else:
                features_data = {k: v for k, v in features_data.items() if k != "pii_guardrail"}
        # Legacy keys (normalized here, like the pii_guardrail alias above):
        # `feedback_workflow` (the per-turn loop gate), `feedback` (its DPO/SFT
        # capture, enable + window_size), and the branch-intermediate
        # `interaction_assessment` snake_case spelling — `interaction-assessment`
        # (kebab-case, the feature-naming convention) subsumes all of them.
        # An explicit kebab-case key wins entirely; with only legacy keys, the
        # `feedback` dict decides the structure/window and any `false` gate
        # disables the feature.
        ia_val = features_data.pop("interaction-assessment", None)
        if ia_val is None:
            ia_val = features_data.pop("interaction_assessment", None)
            if ia_val is not None:
                log_warning("features.interaction_assessment is deprecated; rename it to features.interaction-assessment")
        else:
            features_data.pop("interaction_assessment", None)
        feedback_val = features_data.pop("feedback", None)
        if feedback_val is not None:
            log_warning("features.feedback is deprecated; rename it to features.interaction-assessment")
        legacy_loop = features_data.pop("feedback_workflow", None)
        if legacy_loop is not None:
            log_warning("features.feedback_workflow is deprecated; rename it to features.interaction-assessment")

        sources = [ia_val] if ia_val is not None else [v for v in (feedback_val, legacy_loop) if v is not None]
        gates: list[bool] = []
        window_size: int | None = None
        for value in sources:
            if isinstance(value, dict):
                gates.append(bool(value.get("enable", True)))
                if value.get("window_size") is not None:
                    window_size = value["window_size"]
            elif isinstance(value, FeedbackConfig):
                gates.append(value.enable)
                window_size = value.window_size
            else:  # bool
                gates.append(bool(value))
        features_data["interaction-assessment"] = FeedbackConfig(
            enable=all(gates),
            window_size=window_size if window_size is not None else 5,
        )
        # Terms gate: absent means off (see TermsConfig). Present forms:
        # ``terms-acceptance: false`` or ``{enable, file, url}``; the
        # snake_case spelling is accepted as a legacy alias.
        terms_val = features_data.pop("terms_acceptance", None)
        if "terms-acceptance" in features_data:
            terms_val = features_data["terms-acceptance"]
        if terms_val is not None:
            if isinstance(terms_val, TermsConfig):
                features_data["terms-acceptance"] = terms_val
            elif isinstance(terms_val, dict):
                features_data["terms-acceptance"] = TermsConfig(**terms_val)
            else:
                features_data["terms-acceptance"] = TermsConfig(enable=bool(terms_val))
        from semente.features.model import parse_feature_types

        feature_types = data.get("feature_types") or {}
        parse_feature_types(feature_types)  # fail fast on a bad definition
        manifest = cls(
            name=data.get("name", "semente-app"),
            language=data.get("language", "en"),
            domain_module=data.get("domain_module", "domain"),
            prompts_dir=data.get("prompts_dir"),
            engine=data.get("engine"),
            channels=data.get("channels", ["streamlit"]),
            features=data.get("features", {}),
            models=data.get("models", {}),
            a2a=data.get("a2a") or {},
            property_sources=_parse_property_sources(data.get("property_sources")),
            feature_types=feature_types,
            geo_files=_parse_geo_files(data.get("geo_files")),
            source_dir=Path(path).resolve().parent,
        )
        log_info(
            f"manifest={Path(path)} name={manifest.name} "
            f"engine={manifest.engine or 'default'} language={manifest.language} "
            f"channels={','.join(manifest.channels)}"
        )
        log_debug(f"manifest features: {_feature_summary(manifest.features)}")
        if manifest.models:
            log_debug(f"manifest models: {manifest.models}")
        return manifest

    def to_dict(self) -> dict[str, Any]:
        """The manifest as a YAML-ready dict (stable key order, no None fields)."""
        data: dict[str, Any] = {
            "name": self.name,
            "language": self.language,
            "domain_module": self.domain_module,
        }
        if self.prompts_dir:
            data["prompts_dir"] = self.prompts_dir
        if self.engine:
            data["engine"] = self.engine
        data["channels"] = list(self.channels)
        if self.features:
            data["features"] = {
                key: value.model_dump() if isinstance(value, BaseModel) else value
                for key, value in self.features.items()
            }
        if self.models:
            data["models"] = {k: dict(v) for k, v in self.models.items()}
        if self.a2a:
            data["a2a"] = dict(self.a2a)
        if self.property_sources:
            data["property_sources"] = list(self.property_sources)
        if self.geo_files:
            data["geo_files"] = dict(self.geo_files)
        if self.feature_types:
            data["feature_types"] = dict(self.feature_types)
        return data

    def save(self, path: str | Path) -> None:
        """Write the manifest back to ``semente.yaml`` (stable key order).

        Note: YAML comments are not preserved — manifests are expected to be
        comment-free (the CLI is the editor).
        """
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(self.to_dict(), f, sort_keys=False, allow_unicode=True)
