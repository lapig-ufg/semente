"""Tests of manifest-level enable/disable selection for registered components."""

from semente.components import select_enabled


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
