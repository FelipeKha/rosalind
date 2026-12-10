"""Bounded LRU cache of per-environment SQLAlchemy engines.

The cache key includes the tenant credential version, so rotating a tenant's
retrieval password takes effect on the next request instead of serving pooled
connections that authenticated with the old secret.
"""

from __future__ import annotations

import threading
import uuid
from collections import OrderedDict

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from rosalind_retrieval.application.ports import DataEnvironment

__all__ = ["EngineRegistry"]

_EngineKey = tuple[uuid.UUID, str]


class EngineRegistry:
    """One pool per ``(environment, credential_version)``.

    Eviction disposes idle pooled connections; sessions already checked out keep
    working until they are closed.
    """

    def __init__(
        self,
        *,
        pool_size: int = 5,
        max_overflow: int = 2,
        max_environments: int = 32,
        statement_timeout_ms: int = 10000,
    ) -> None:
        self._pool_size = pool_size
        self._max_overflow = max_overflow
        self._max_environments = max(1, max_environments)
        self._statement_timeout_ms = max(1, statement_timeout_ms)
        self._engines: OrderedDict[_EngineKey, Engine] = OrderedDict()
        self._lock = threading.Lock()

    def session(self, environment: DataEnvironment) -> Session:
        return Session(self._engine(environment))

    def _engine(self, environment: DataEnvironment) -> Engine:
        key: _EngineKey = (environment.id, environment.credential_version)
        with self._lock:
            existing = self._engines.get(key)
            if existing is not None:
                self._engines.move_to_end(key)
                return existing
            engine = create_engine(
                environment.database_url,
                pool_size=self._pool_size,
                max_overflow=self._max_overflow,
                pool_pre_ping=True,
                pool_recycle=1800,
                connect_args={
                    "options": f"-c statement_timeout={self._statement_timeout_ms}"
                },
            )
            self._engines[key] = engine
            self._evict_locked()
            return engine

    def _evict_locked(self) -> None:
        while len(self._engines) > self._max_environments:
            _, evicted = self._engines.popitem(last=False)
            evicted.dispose()

    def dispose(self) -> None:
        with self._lock:
            for engine in self._engines.values():
                engine.dispose()
            self._engines.clear()
