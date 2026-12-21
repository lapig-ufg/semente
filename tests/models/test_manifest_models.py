import pytest
import yaml

from semente.agents.build_agent import _resolve_fallback_model_spec, _resolve_model_spec
from semente.manifest import Manifest


def _load(tmp_path, models, **extra):
    path = tmp_path / "semente.yaml"
    data = {"name": "t", **extra}
    if models is not None:
        data["models"] = models
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return Manifest.load(path)


def test_old_manifest_loads_and_round_trips(tmp_path):
    models = {
        "primary": {"provider": "google", "id": "gemini-3.5-flash-lite"},
        "fallback": {"provider": "ollama", "id": "gemma4:31b-cloud"},
    }
    m = _load(tmp_path, models)
    assert m.models == models
    assert m.to_dict()["models"] == models


def test_absent_models_is_empty(tmp_path):
    assert _load(tmp_path, None).models == {}
    assert _load(tmp_path, None).to_dict().get("models") is None


def test_full_routing_block_round_trips(tmp_path):
    models = {
        "primary": {"provider": "google", "id": "light"},
        "routes": {"heavy": {"provider": "google", "id": "pro", "thinking": "high"}},
        "router": {"evaluator": "heuristic", "options": {"min_chars": 300}},
    }
    m = _load(tmp_path, models)
    assert m.to_dict()["models"] == models
    # to_dict is a copy: mutating it never touches the manifest
    m.to_dict()["models"]["routes"]["heavy"]["id"] = "x"
    assert m.models["routes"]["heavy"]["id"] == "pro"


@pytest.mark.parametrize(
    "models, message",
    [
        ("nope", "models must be a mapping"),
        ({"primary": "gemini"}, "models.primary must be a mapping"),
        ({"routes": ["a"]}, "models.routes must be a mapping"),
        ({"routes": {"Heavy": {"provider": "g", "id": "x"}}}, "invalid route name"),
        ({"routes": {"1abc": {"provider": "g", "id": "x"}}}, "invalid route name"),
        ({"routes": {"primary": {"provider": "g", "id": "x"}}}, "reserved"),
        ({"routes": {"fallback": {"provider": "g", "id": "x"}}}, "reserved"),
        ({"routes": {"heavy": {"id": "x"}}}, "models.routes.heavy.provider is required"),
        ({"routes": {"heavy": {"provider": "g"}}}, "models.routes.heavy.id is required"),
        ({"routes": {"heavy": "x"}}, "models.routes.heavy must be a mapping"),
        ({"router": {"evaluator": "heuristic"}}, "models.router requires models.routes"),
        (
            {"routes": {"heavy": {"provider": "g", "id": "x"}}, "router": {"evaluator": 3}},
            "models.router.evaluator must be a string",
        ),
        (
            {"routes": {"heavy": {"provider": "g", "id": "x"}}, "router": {"options": [1]}},
            "models.router.options must be a mapping",
        ),
        ({"router": "x", "routes": {"heavy": {"provider": "g", "id": "x"}}}, "models.router must be a mapping"),
    ],
)
def test_invalid_models_blocks(tmp_path, models, message):
    with pytest.raises(ValueError, match=message):
        _load(tmp_path, models)


@pytest.mark.parametrize("bad", [True, False, -1, "max", 1.5, ["high"]])
def test_invalid_thinking(tmp_path, bad):
    with pytest.raises(ValueError, match=r"models\.primary\.thinking"):
        _load(tmp_path, {"primary": {"provider": "google", "id": "x", "thinking": bad}})
    with pytest.raises(ValueError, match=r"models\.routes\.heavy\.thinking"):
        _load(tmp_path, {"routes": {"heavy": {"provider": "g", "id": "x", "thinking": bad}}})


@pytest.mark.parametrize("good", ["off", "minimal", "low", "medium", "high", 0, 1024])
def test_valid_thinking(tmp_path, good):
    m = _load(tmp_path, {"primary": {"provider": "google", "id": "x", "thinking": good}})
    assert _resolve_model_spec(m).thinking == good


def test_unknown_keys_warn_not_fail(tmp_path, monkeypatch):
    import semente.manifest as manifest_module

    warnings = []
    monkeypatch.setattr(manifest_module, "log_warning", warnings.append)
    m = _load(
        tmp_path,
        {"primary": {"provider": "google", "id": "x", "temperature": 1}, "extra": 1},
    )
    assert m.models["primary"]["temperature"] == 1
    assert any("temperature" in w for w in warnings)
    assert any("'extra'" in w for w in warnings)


def test_resolve_specs_carry_thinking(tmp_path):
    m = _load(
        tmp_path,
        {
            "primary": {"provider": "google", "id": "p", "thinking": "low"},
            "fallback": {"provider": "ollama", "id": "f", "thinking": "off"},
        },
    )
    assert _resolve_model_spec(m).thinking == "low"
    assert _resolve_fallback_model_spec(m).thinking == "off"
    plain = _load(tmp_path, {"primary": {"provider": "google", "id": "p"}})
    assert _resolve_model_spec(plain).thinking is None
