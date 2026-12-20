"""Tests of build_app registration and the manifest/DomainSpec enable/disable layers."""

from types import SimpleNamespace

import pytest
import yaml
from fastapi import FastAPI

import semente.core.harness as harness_module
from semente.build import build_app
from semente.channels import Channel
from semente.gates import GateChain
from semente.interfaces import Interface


class RecordingChannel(Channel):
    type = "recording"

    def __init__(self):
        self.mounted = None

    def mount(self, app: FastAPI, *, harness, manifest) -> None:
        self.mounted = (app, harness, manifest)


class RecordingInterface(Interface):
    type = "recording-interface"

    def __init__(self):
        self.mounted = None

    def mount(self, app: FastAPI, *, harness, manifest) -> None:
        self.mounted = (app, harness, manifest)


def _manifest(tmp_path, *, channels=("streamlit",), interfaces=(), gates=()):
    path = tmp_path / "semente.yaml"
    data = {"name": "test-app", "channels": list(channels)}
    if interfaces:
        data["interfaces"] = list(interfaces)
    if gates:
        data["gates"] = list(gates)
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def _fake_harness(*, channels=(), interfaces=()):
    return SimpleNamespace(
        name="test-app",
        store=None,
        domain_spec=SimpleNamespace(channels=list(channels), interfaces=list(interfaces)),
        gates=GateChain([]),
    )


def _patch_harness(monkeypatch, harness):
    captured = {}

    def fake_get_harness(path, *, gates=None):
        captured["path"] = path
        captured["gates"] = gates
        return harness

    monkeypatch.setattr(harness_module, "get_harness", fake_get_harness)
    return captured


def test_explicit_registration_mounts_enabled_components(tmp_path, monkeypatch):
    _patch_harness(monkeypatch, _fake_harness())
    path = _manifest(tmp_path, channels=("streamlit", "recording"), interfaces=("recording-interface",))
    channel, iface = RecordingChannel(), RecordingInterface()

    app = build_app(path, channels=[channel], interfaces=[iface])

    assert channel.mounted is not None
    assert iface.mounted is not None
    assert channel.mounted[0] is app
    assert iface.mounted[0] is app
    assert channel.mounted[1] is iface.mounted[1]


def test_component_not_enabled_by_manifest_is_inert(tmp_path, monkeypatch):
    _patch_harness(monkeypatch, _fake_harness())
    path = _manifest(tmp_path, channels=("streamlit",))
    channel = RecordingChannel()

    build_app(path, channels=[channel], interfaces=[])

    assert channel.mounted is None


def test_domain_can_narrow_the_enabled_set(tmp_path, monkeypatch):
    _patch_harness(monkeypatch, _fake_harness(channels=("other",)))
    path = _manifest(tmp_path, channels=("streamlit", "recording"))
    channel = RecordingChannel()

    build_app(path, channels=[channel], interfaces=[])

    assert channel.mounted is None


def test_empty_lists_enable_every_registered_component(tmp_path, monkeypatch):
    _patch_harness(monkeypatch, _fake_harness())
    path = _manifest(tmp_path, channels=(), interfaces=())
    channel = RecordingChannel()

    build_app(path, channels=[channel], interfaces=[])

    assert channel.mounted is not None


def test_gate_instances_reach_get_harness(tmp_path, monkeypatch):
    captured = _patch_harness(monkeypatch, _fake_harness())
    path = _manifest(tmp_path)
    gate = object()

    build_app(path, channels=[], interfaces=[], gates=[gate])

    assert captured["gates"] == [gate]


def test_builtin_interface_defaults_from_manifest(tmp_path, monkeypatch):
    _patch_harness(monkeypatch, _fake_harness())
    path = _manifest(tmp_path, channels=(), interfaces=("a2a",))

    app = build_app(path)

    paths = {getattr(route, "path", "") for route in app.routes}
    assert "/.well-known/agent-card.json" in paths
    assert "/a2a" in paths


def test_manifest_builtin_interface_is_imported_when_missing(tmp_path, monkeypatch):
    _patch_harness(monkeypatch, _fake_harness())
    path = _manifest(tmp_path, channels=(), interfaces=("a2a", "recording-interface"))
    iface = RecordingInterface()

    app = build_app(path, channels=[], interfaces=[iface])

    assert iface.mounted is not None
    paths = {getattr(route, "path", "") for route in app.routes}
    assert "/a2a" in paths


def test_manifest_builtin_channel_is_imported_when_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "token")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123")
    _patch_harness(monkeypatch, _fake_harness())
    path = _manifest(tmp_path, channels=("streamlit", "whatsapp"))

    app = build_app(path, channels=[], interfaces=[])

    paths = {getattr(route, "path", "") for route in app.routes}
    assert any(path.startswith("/whatsapp") for path in paths)


def test_base_api_is_always_mounted(tmp_path, monkeypatch):
    _patch_harness(monkeypatch, _fake_harness())
    path = _manifest(tmp_path)

    app = build_app(path, channels=[], interfaces=[])

    paths = {getattr(route, "path", "") for route in app.routes}
    assert "/v1/health" in paths
    assert "/v1/runs" in paths
    assert "/v1/users/{user_id}/session_state" in paths


def test_wrong_contract_raises(tmp_path, monkeypatch):
    _patch_harness(monkeypatch, _fake_harness())
    path = _manifest(tmp_path)

    with pytest.raises(TypeError, match="does not implement Channel"):
        build_app(path, channels=[object()], interfaces=[])
