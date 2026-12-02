"""Bounded LRU cache of per-environment SQLAlchemy engines."""

from __future__ import annotations

import threading
import uuid
from collections import OrderedDict

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from rosalind_retrieval.application.ports import DataEnvironment

__all__ = ["EngineRegistry"]


class EngineRegistry:
    """One pool per environment, bounded by ``max_environments``.

    Eviction disposes idle pooled connections; sessions already checked out keep
    working until they are closed.
    """

    def __init__(
        self,
        *,
        pool_size: int = 5,
        max_overflow: int = 2,
        max_environments: int = 32,
    ) -> None:
        self._pool_size = pool_size
        self._max_overflow = max_overflow
        self._max_environments = max(1, max_environments)
        self._engines: OrderedDict[uuid.UUID, Engine] = OrderedDict()
        self._lock = threading.Lock()

    def session(self, environment: DataEnvironment) -> Session:
        return Session(self._engine(environment))

    def _engine(self, environment: DataEnvironment) -> Engine:
        with self._lock:
            existing = self._engines.get(environment.id)
            if existing is not None:
                self._engines.move_to_end(environment.id)
                return existing
            engine = create_engine(
                environment.database_url,
                pool_size=self._pool_size,
                max_overflow=self._max_overflow,
                pool_pre_ping=True,
                pool_recycle=1800,
            )
            self._engines[environment.id] = engine
            while len(self._engines) > self._max_environments:
                _, evicted = self._engines.popitem(last=False)
                evicted.dispose()
            return engine

    def dispose(self) -> None:
        with self._lock:
            for engine in self._engines.values():
                engine.dispose()
            self._engines.clear()
