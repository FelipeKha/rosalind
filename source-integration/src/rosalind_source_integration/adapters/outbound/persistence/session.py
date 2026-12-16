"""Session factory for the per-user source database."""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


@lru_cache(maxsize=32)
def _engine_for_url(database_url: str) -> Engine:
    return create_engine(database_url, pool_pre_ping=True)


def create_session_factory(
    database_url: str,
) -> sessionmaker[Session]:
    engine = _engine_for_url(database_url)
    return sessionmaker(bind=engine, expire_on_commit=False)
