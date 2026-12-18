import pytest

from semente.property_sources import registry


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(registry, "_factories", dict(registry._factories))
    monkeypatch.setattr(registry, "_instances", {})
    monkeypatch.delenv("SEMENTE_PROPERTY_SOURCES", raising=False)
    monkeypatch.delenv("SEMENTE_MANIFEST", raising=False)
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def isolated_geo_files(monkeypatch):
    from semente.features import geo_files

    monkeypatch.setattr(geo_files, "_geo_files", {})


@pytest.fixture(autouse=True)
def isolated_manager(monkeypatch):
    from semente.features import manager
    from semente.features.store import InMemoryFeatureStore

    monkeypatch.setattr(manager, "_manager", None)
    monkeypatch.setattr(manager, "_default_store", InMemoryFeatureStore)
