import pytest

from semente.property_sources import registry


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(registry, "_factories", dict(registry._factories))
    monkeypatch.setattr(registry, "_instances", {})
    monkeypatch.delenv("SEMENTE_PROPERTY_SOURCES", raising=False)
    monkeypatch.delenv("SEMENTE_MANIFEST", raising=False)
    monkeypatch.chdir(tmp_path)
