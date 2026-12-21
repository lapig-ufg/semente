import threading

import pytest
from sqlalchemy import create_engine

from semente.features.model import DuplicateFeatureError, Feature, FeatureNotFoundError
from semente.features.store import InMemoryFeatureStore, SqlFeatureStore

POLY = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}


def make(id, owner="u1", type="farm", created="2026-01-01T00:00:00Z", **kw):
    return Feature(id=id, type=type, geometry=POLY, owner_id=owner, created_at=created, updated_at=created, **kw)


@pytest.fixture(params=["memory", "sqlite"])
def store(request, tmp_path):
    if request.param == "memory":
        return InMemoryFeatureStore()
    return SqlFeatureStore(create_engine(f"sqlite:///{tmp_path}/f.db", connect_args={"check_same_thread": False}))


def test_crud_roundtrip(store):
    store.add(make("a", name="Alpha", attributes={"herd_size": 3}, area_ha=1.5, source="x", source_id="s1"))
    got = store.get("a")
    assert got.name == "Alpha" and got.attributes == {"herd_size": 3} and got.area_ha == 1.5
    assert got.geometry == POLY and got.source_id == "s1"
    store.replace(got.model_copy(update={"name": "Beta"}))
    assert store.get("a").name == "Beta"
    store.delete("a")
    assert store.get("a") is None


def test_list_filters_and_order(store):
    store.add(make("b", created="2026-01-02T00:00:00Z"))
    store.add(make("a", created="2026-01-02T00:00:00Z"))
    store.add(make("c", owner="u2", type="plot", created="2026-01-01T00:00:00Z"))
    assert [f.id for f in store.list()] == ["c", "a", "b"]
    assert [f.id for f in store.list(owner_id="u1")] == ["a", "b"]
    assert [f.id for f in store.list(type="plot")] == ["c"]
    assert store.list(owner_id="nobody") == []


def test_duplicate_id(store):
    store.add(make("a"))
    with pytest.raises(DuplicateFeatureError):
        store.add(make("a", owner="u2"))
    assert store.get("a").owner_id == "u1"


def test_missing_replace_and_delete(store):
    with pytest.raises(FeatureNotFoundError):
        store.replace(make("ghost"))
    with pytest.raises(FeatureNotFoundError):
        store.delete("ghost")


def test_returned_objects_are_copies(store):
    store.add(make("a", attributes={"k": 1}))
    store.get("a").attributes["k"] = 99
    store.list()[0].attributes["k"] = 99
    assert store.get("a").attributes == {"k": 1}


def _run(threads):
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def test_concurrent_distinct_adds(store):
    _run([threading.Thread(target=store.add, args=(make(f"id{i}"),)) for i in range(20)])
    assert len(store.list()) == 20


def test_concurrent_same_id_one_winner(store):
    outcomes = []

    def attempt(i):
        try:
            store.add(make("same", owner=f"u{i}"))
            outcomes.append("ok")
        except DuplicateFeatureError:
            outcomes.append("dup")

    _run([threading.Thread(target=attempt, args=(i,)) for i in range(10)])
    assert sorted(outcomes) == ["dup"] * 9 + ["ok"]
    assert len(store.list()) == 1


def test_concurrent_updates_of_different_features(store):
    for i in range(10):
        store.add(make(f"id{i}"))

    def update(i):
        store.replace(store.get(f"id{i}").model_copy(update={"name": f"n{i}"}))

    _run([threading.Thread(target=update, args=(i,)) for i in range(10)])
    assert {f.id: f.name for f in store.list()} == {f"id{i}": f"n{i}" for i in range(10)}


def test_sql_store_persists_across_instances(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/p.db")
    SqlFeatureStore(engine).add(make("a"))
    assert SqlFeatureStore(engine).get("a") is not None
