"""PostgreSQL session advisory locking for migrations.

PostgreSQL advisory locks are cluster-wide, so the key must be namespaced per
target database (not just "rosalind migrations"), otherwise migrations against
different user databases on the same cluster would serialize needlessly. The
lock is session-level: the migration runner must execute Alembic on the same
SQLAlchemy connection that acquired it.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import text
from sqlalchemy.engine import Connection

_LOCK_NAMESPACE = "rosalind:migrations"

_UINT64 = 1 << 64
_INT64 = 1 << 63


class AdvisoryLockTimeout(RuntimeError):
    """The migration lock could not be acquired within the configured wait."""


def migration_lock_key(database_name: str) -> int:
    """Stable signed-64-bit advisory lock key for one target database."""
    digest = hashlib.blake2b(
        f"{_LOCK_NAMESPACE}:{database_name}".encode(), digest_size=8
    ).digest()
    value = int.from_bytes(digest, "big")
    if value >= _INT64:
        value -= _UINT64
    return value


class AdvisoryLock:
    def __init__(self, connection: Connection, key: int) -> None:
        self._connection = connection
        self._key = key

    def try_acquire(self) -> bool:
        result = self._connection.execute(
            text("SELECT pg_try_advisory_lock(:key)"), {"key": self._key}
        )
        return bool(result.scalar())

    def release(self) -> None:
        self._connection.execute(
            text("SELECT pg_advisory_unlock(:key)"), {"key": self._key}
        )


@contextmanager
def acquire_migration_lock(
    connection: Connection,
    *,
    database_name: str,
    timeout_seconds: float = 30.0,
    poll_seconds: float = 0.2,
) -> Iterator[None]:
    """Hold the per-database migration lock for the duration of the block."""
    lock = AdvisoryLock(connection, migration_lock_key(database_name))
    deadline = time.monotonic() + timeout_seconds
    while not lock.try_acquire():
        if time.monotonic() >= deadline:
            raise AdvisoryLockTimeout(
                f"could not acquire migration lock for {database_name} "
                f"within {timeout_seconds}s"
            )
        time.sleep(min(poll_seconds, max(0.0, deadline - time.monotonic())))
    try:
        yield
    finally:
        lock.release()
