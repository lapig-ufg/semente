"""Manifest save/load roundtrip and key stability."""

from pathlib import Path

import pytest

from semente.manifest import FeedbackConfig, Manifest, TermsConfig


def test_save_load_roundtrip(tmp_path):
    """What save() writes, load() reads back unchanged.

    ``load()`` injects the default ``interaction-assessment`` feature as a
    ``FeedbackConfig`` (with ``enable``/``window_size``) — the roundtrip is
    stable once compared through ``to_dict``.
    """
    path = tmp_path / "semente.yaml"
    manifest = Manifest(
        name="roundtrip",
        language="pt-BR",
        domain_module="domain",
        prompts_dir="domain/prompts",
        engine="bare",
        channels=["streamlit", "whatsapp"],
        features={"tts": True, "summarization": False},
        models={"primary": {"provider": "google", "id": "m"}},
    )
    manifest.save(path)
    loaded = Manifest.load(path)
    assert loaded.name == "roundtrip"
    assert loaded.language == "pt-BR"
    assert loaded.engine == "bare"
    assert loaded.channels == ["streamlit", "whatsapp"]
    assert loaded.features["tts"] is True
    assert loaded.features["summarization"] is False

    assert loaded.features["interaction-assessment"] == FeedbackConfig(enable=True, window_size=5)
    assert loaded.models == {"primary": {"provider": "google", "id": "m"}}


def test_load_keeps_explicit_interaction_assessment(tmp_path):
    """An explicit nested interaction-assessment key survives the roundtrip."""
    path = tmp_path / "semente.yaml"
    manifest = Manifest(
        name="ia",
        features={"interaction-assessment": {"enable": True, "window_size": 10}},
    )
    manifest.save(path)
    loaded = Manifest.load(path)
    assert loaded.features["interaction-assessment"] == FeedbackConfig(enable=True, window_size=10)


def test_save_stable_key_order(tmp_path):
    """First keys in the file: name, language, domain_module (readable diffs)."""
    path = tmp_path / "semente.yaml"
    Manifest(name="ordered").save(path)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if not line.startswith("features:") and not line.startswith("  ") ]
    assert lines[0] == "name: ordered"
    assert lines[1] == "language: en"
    assert lines[2] == "domain_module: domain"


def test_save_omits_unset_optionals(tmp_path):
    """engine=None and models={} are not written (they mean 'use defaults')."""
    path = tmp_path / "semente.yaml"
    Manifest(name="minimal").save(path)
    content = path.read_text(encoding="utf-8")
    assert "engine" not in content
    assert "models" not in content


def test_load_after_cli_save(tmp_path):
    """A CLI-edited manifest (features dict mutated) still loads."""
    path = tmp_path / "semente.yaml"
    Manifest(name="cli-edit", features={}).save(path)
    m = Manifest.load(path)
    m.features = {**m.features, "tts": False}
    m.save(path)
    reloaded = Manifest.load(path)
    assert reloaded.features["tts"] is False


# ---------------------------------------------------------------------
# features.terms-acceptance
# ---------------------------------------------------------------------
def test_terms_absent_means_off(tmp_path):
    """A domain-neutral default: no key, no terms gate and no injected config."""
    path = tmp_path / "semente.yaml"
    path.write_text("name: no-terms\n", encoding="utf-8")
    loaded = Manifest.load(path)
    assert "terms-acceptance" not in loaded.features


def test_terms_bool_and_mapping_forms(tmp_path):
    path = tmp_path / "a.yaml"
    path.write_text("name: a\nfeatures:\n  terms-acceptance: true\n", encoding="utf-8")
    assert Manifest.load(path).features["terms-acceptance"] == TermsConfig(enable=True)

    path = tmp_path / "b.yaml"
    path.write_text(
        "name: b\nfeatures:\n  terms-acceptance:\n"
        "    enable: true\n    file: domain/terms.md\n    url: https://x.test/t\n",
        encoding="utf-8",
    )
    assert Manifest.load(path).features["terms-acceptance"] == TermsConfig(
        enable=True, file="domain/terms.md", url="https://x.test/t"
    )


def test_terms_roundtrip_and_source_dir(tmp_path):
    path = tmp_path / "nested" / "semente.yaml"
    path.parent.mkdir()
    Manifest(
        name="terms-app",
        features={"terms-acceptance": TermsConfig(enable=True, file="terms.md")},
    ).save(path)

    loaded = Manifest.load(path)
    assert loaded.source_dir == path.parent.resolve()
    assert loaded.features["terms-acceptance"] == TermsConfig(enable=True, file="terms.md")
    assert loaded.to_dict()["features"]["terms-acceptance"] == {
        "enable": True, "file": "terms.md", "url": ""
    }

def test_component_lists_load_and_roundtrip(tmp_path):
    """channels/interfaces/gates are independent enable/disable lists."""
    path = tmp_path / "semente.yaml"
    path.write_text(
        "name: components\n"
        "channels: [streamlit, simple]\n"
        "interfaces: [a2a]\n"
        "gates: [max-length]\n",
        encoding="utf-8",
    )
    loaded = Manifest.load(path)
    assert loaded.channels == ["streamlit", "simple"]
    assert loaded.interfaces == ["a2a"]
    assert loaded.gates == ["max-length"]

    loaded.save(path)
    again = Manifest.load(path)
    assert again.channels == ["streamlit", "simple"]
    assert again.interfaces == ["a2a"]
    assert again.gates == ["max-length"]


def test_property_sources_parsing_and_roundtrip(tmp_path):
    path = tmp_path / "semente.yaml"

    def load(value):
        path.write_text(f"name: a\nproperty_sources: {value}\n", encoding="utf-8")
        return Manifest.load(path)

    assert load("registry").property_sources == ["registry"]
    assert load("[a, b]").property_sources == ["a", "b"]
    assert load("null").property_sources == []
    assert load('" "').property_sources == []
    for bad in ("3", "[1, 2]", "{a: b}"):
        with pytest.raises(ValueError, match="property_sources"):
            load(bad)
    manifest = load("[registry]")
    assert manifest.to_dict()["property_sources"] == ["registry"]
    manifest.save(path)
    assert Manifest.load(path).property_sources == ["registry"]
    assert "property_sources" not in Manifest(name="plain").to_dict()


def test_feature_types_and_geo_files_roundtrip(tmp_path):
    path = tmp_path / "semente.yaml"
    path.write_text(
        "name: a\n"
        "geo_files:\n  plots: data/plots.geojson\n"
        "feature_types:\n  farm:\n    description: A farm\n    attributes:\n"
        "      owner_name: {type: str, required: true}\n      irrigated: bool\n",
        encoding="utf-8",
    )
    manifest = Manifest.load(path)
    assert manifest.geo_files == {"plots": "data/plots.geojson"}
    assert manifest.feature_types["farm"]["attributes"]["irrigated"] == "bool"
    data = manifest.to_dict()
    assert data["geo_files"] == manifest.geo_files and data["feature_types"] == manifest.feature_types
    manifest.save(path)  # the CLI save() must not erase the new keys
    assert Manifest.load(path).feature_types == manifest.feature_types
    assert Manifest.load(path).geo_files == manifest.geo_files


def test_feature_types_and_geo_files_absent_are_omitted():
    manifest = Manifest(name="plain")
    assert manifest.feature_types == {} and manifest.geo_files == {}
    assert "feature_types" not in manifest.to_dict() and "geo_files" not in manifest.to_dict()


def test_invalid_feature_types_and_geo_files_fail_at_load(tmp_path):
    path = tmp_path / "semente.yaml"
    for body, match in (
        ("feature_types:\n  farm:\n    attributes:\n      a: decimal\n", "feature_types.farm"),
        ("feature_types: [farm]\n", "feature_types"),
        ("geo_files: [a.geojson]\n", "geo_files"),
        ("geo_files:\n  plots: 3\n", "geo_files"),
    ):
        path.write_text("name: a\n" + body, encoding="utf-8")
        with pytest.raises(ValueError, match=match):
            Manifest.load(path)


def _load_yaml(tmp_path, body):
    import yaml

    path = tmp_path / "semente.yaml"
    path.write_text(yaml.safe_dump({"name": "t", **body}), encoding="utf-8")
    return Manifest.load(path)


def test_whatsapp_block_round_trips(tmp_path):
    block = {"location_pin": {"source": "plots", "feature_type": "farm"}}
    manifest = _load_yaml(tmp_path, {"whatsapp": block})
    assert manifest.whatsapp == block
    assert manifest.to_dict()["whatsapp"] == block
    out = tmp_path / "out.yaml"
    manifest.save(out)
    assert Manifest.load(out).whatsapp == block


def test_absent_whatsapp_block_is_not_written(tmp_path):
    manifest = _load_yaml(tmp_path, {})
    assert manifest.whatsapp == {}
    assert "whatsapp" not in manifest.to_dict()
    assert _load_yaml(tmp_path, {"whatsapp": None}).whatsapp == {}


def test_source_only_pin_is_valid(tmp_path):
    assert _load_yaml(tmp_path, {"whatsapp": {"location_pin": {"source": "plots"}}}).whatsapp["location_pin"] == {
        "source": "plots"
    }


@pytest.mark.parametrize(
    "block, message",
    [
        ("x", "whatsapp must be a mapping"),
        ({"location_pin": "plots"}, "whatsapp.location_pin must be a mapping"),
        ({"location_pin": {"source": 3}}, "whatsapp.location_pin.source must be a non-empty string"),
        ({"location_pin": {"feature_type": ""}}, "whatsapp.location_pin.feature_type must be a non-empty string"),
        ({"location_pin": {"source": ["a"]}}, "whatsapp.location_pin.source"),
    ],
)
def test_invalid_whatsapp_blocks(tmp_path, block, message):
    with pytest.raises(ValueError, match=message):
        _load_yaml(tmp_path, {"whatsapp": block})


def test_unknown_whatsapp_keys_warn(tmp_path, monkeypatch):
    import semente.manifest as manifest_module

    warnings = []
    monkeypatch.setattr(manifest_module, "log_warning", warnings.append)
    _load_yaml(tmp_path, {"whatsapp": {"other": 1, "location_pin": {"zzz": "a"}}})
    assert any("'other'" in w for w in warnings) and any("'zzz'" in w for w in warnings)


@pytest.mark.parametrize(
    "body, fragment",
    [
        ({"models": {"primry": {"provider": "google", "id": "x"}}}, "'primry' under models"),
        ({"models": {"primary": {"provider": "google", "id": "x", "foo": 1}}}, "'foo' under models.primary"),
        ({"models": {"routes": {"heavy": {"provider": "g", "id": "x", "foo": 1}}}}, "'foo' under models.routes.heavy"),
        ({"whatsapp": {"location_pin": {"foo": "a", "source": "s"}}}, "'foo' under whatsapp.location_pin"),
        ({"whatsapp": {"location_pin": {"feature_type": "farm"}}}, "feature_type has no effect without"),
    ],
)
def test_typos_and_dead_keys_warn_at_load_without_failing(tmp_path, monkeypatch, body, fragment):
    import semente.manifest as manifest_module

    warnings = []
    monkeypatch.setattr(manifest_module, "log_warning", warnings.append)
    _load_yaml(tmp_path, body)  # must not raise
    assert any(fragment in w for w in warnings), warnings
