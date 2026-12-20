"""Tests of manifest-level enable/disable selection for registered components."""

from types import SimpleNamespace

from semente.components import import_builtin, select_enabled, with_builtins


def test_empty_layers_enable_every_registered_component():
    enabled = select_enabled(
        kind="channels",
        registered=["whatsapp", "simple"],
        manifest_names=[],
        domain_names=[],
    )
    assert enabled == ["whatsapp", "simple"]


def test_manifest_only_restricts():
    enabled = select_enabled(
        kind="channels",
        registered=["whatsapp", "simple"],
        manifest_names=["simple"],
        domain_names=[],
    )
    assert enabled == ["simple"]


def test_domain_only_restricts():
    enabled = select_enabled(
        kind="channels",
        registered=["whatsapp", "simple"],
        manifest_names=[],
        domain_names=["whatsapp"],
    )
    assert enabled == ["whatsapp"]


def test_both_layers_intersect():
    enabled = select_enabled(
        kind="gates",
        registered=["max-length", "profanity"],
        manifest_names=["max-length", "profanity"],
        domain_names=["max-length"],
    )
    assert enabled == ["max-length"]


def test_unknown_names_are_ignored_and_ignored_names_do_not_warn(caplog):
    enabled = select_enabled(
        kind="channels",
        registered=["simple"],
        manifest_names=["streamlit", "typo"],
        domain_names=[],
        ignore_unknown=("streamlit",),
    )
    assert enabled == []
    assert "typo" in caplog.text
    assert "streamlit" not in caplog.text


def test_import_builtin_components_by_name():
    from semente.channels.messaging.whatsapp import Whatsapp
    from semente.gates.budget import MaxLengthGate
    from semente.interfaces.agents.a2a import A2A

    assert isinstance(import_builtin("channels", "whatsapp"), Whatsapp)
    assert isinstance(import_builtin("interfaces", "a2a"), A2A)
    assert isinstance(import_builtin("gates", "max-length"), MaxLengthGate)
    assert import_builtin("channels", "missing") is None


def test_with_builtins_keeps_explicit_instances():
    explicit = SimpleNamespace(type="whatsapp")
    assert with_builtins("channels", [explicit], ["whatsapp"]) == [explicit]


def test_with_builtins_imports_missing_manifest_names():
    from semente.gates.budget import MaxLengthGate

    gates = with_builtins("gates", [], ["max-length"])
    assert len(gates) == 1
    assert isinstance(gates[0], MaxLengthGate)
