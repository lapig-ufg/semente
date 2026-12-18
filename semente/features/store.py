"""Feature persistence: a small ``FeatureStore`` protocol, an in-memory store and a SQL store."""

from __future__ import annotations

import threading
from typing import Optional, Protocol

from semente.features.model import DuplicateFeatureError, Feature, FeatureNotFoundError

_FIELDS = tuple(Feature.model_fields)


class FeatureStore(Protocol):
    """Storage port. Implementations must make writes safe under concurrent callers."""

    def add(self, feature: Feature) -> Feature:
        """Raises DuplicateFeatureError when the id exists."""
        ...

    def get(self, feature_id: str) -> Optional[Feature]: ...

    def list(self, owner_id: Optional[str] = None, type: Optional[str] = None) -> list[Feature]:
        """Ordered by ``created_at`` then ``id``; filters are optional."""
        ...

    def replace(self, feature: Feature) -> Feature:
        """Raises FeatureNotFoundError when the id is absent."""
        ...

    def delete(self, feature_id: str) -> None:
        """Raises FeatureNotFoundError when the id is absent."""
        ...


def _matches(feature: Feature, owner_id: Optional[str], type: Optional[str]) -> bool:
    return (owner_id is None or feature.owner_id == owner_id) and (type is None or feature.type == type)


class InMemoryFeatureStore:
    """Dict-backed store for tests and demos; keeps deep copies so callers cannot mutate stored state."""

    def __init__(self) -> None:
        self._items: dict[str, Feature] = {}
        self._lock = threading.Lock()

    def add(self, feature: Feature) -> Feature:
        with self._lock:
            if feature.id in self._items:
                raise DuplicateFeatureError(f"feature {feature.id!r} already exists")
            self._items[feature.id] = feature.model_copy(deep=True)
        return feature

    def get(self, feature_id: str) -> Optional[Feature]:
        with self._lock:
            found = self._items.get(feature_id)
            return found.model_copy(deep=True) if found else None

    def list(self, owner_id: Optional[str] = None, type: Optional[str] = None) -> list[Feature]:
        with self._lock:
            items = [f.model_copy(deep=True) for f in self._items.values() if _matches(f, owner_id, type)]
        return sorted(items, key=lambda f: (f.created_at, f.id))

    def replace(self, feature: Feature) -> Feature:
        with self._lock:
            if feature.id not in self._items:
                raise FeatureNotFoundError(f"feature {feature.id!r} not found")
            self._items[feature.id] = feature.model_copy(deep=True)
        return feature

    def delete(self, feature_id: str) -> None:
        with self._lock:
            if self._items.pop(feature_id, None) is None:
                raise FeatureNotFoundError(f"feature {feature_id!r} not found")


class SqlFeatureStore:
    """SQLAlchemy store (table ``features``). Duplicate ids are caught by the primary key, so it is
    race-safe across processes; updates are last-writer-wins per row."""

    def __init__(self, engine=None) -> None:
        from sqlalchemy.orm import sessionmaker

        from semente.database.models.feature import FeatureRecord

        if engine is None:
            from semente.database.session import engine
        self._record = FeatureRecord
        FeatureRecord.__table__.create(bind=engine, checkfirst=True)
        self._session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        self._lock = threading.Lock()

    def _to_feature(self, row) -> Feature:
        return Feature(**{name: getattr(row, name) for name in _FIELDS})

    def add(self, feature: Feature) -> Feature:
        from sqlalchemy.exc import IntegrityError

        with self._lock, self._session() as session:
            session.add(self._record(**feature.model_dump()))
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise DuplicateFeatureError(f"feature {feature.id!r} already exists") from exc
        return feature

    def get(self, feature_id: str) -> Optional[Feature]:
        with self._session() as session:
            row = session.get(self._record, feature_id)
            return self._to_feature(row) if row else None

    def list(self, owner_id: Optional[str] = None, type: Optional[str] = None) -> list[Feature]:
        with self._session() as session:
            query = session.query(self._record)
            if owner_id is not None:
                query = query.filter(self._record.owner_id == owner_id)
            if type is not None:
                query = query.filter(self._record.type == type)
            return [self._to_feature(r) for r in query.order_by(self._record.created_at, self._record.id)]

    def replace(self, feature: Feature) -> Feature:
        with self._lock, self._session() as session:
            row = session.get(self._record, feature.id, with_for_update=True)
            if row is None:
                raise FeatureNotFoundError(f"feature {feature.id!r} not found")
            for name, value in feature.model_dump().items():
                setattr(row, name, value)
            session.commit()
        return feature

    def delete(self, feature_id: str) -> None:
        with self._lock, self._session() as session:
            row = session.get(self._record, feature_id, with_for_update=True)
            if row is None:
                raise FeatureNotFoundError(f"feature {feature_id!r} not found")
            session.delete(row)
            session.commit()
