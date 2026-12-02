"""Resolve an account to its active per-user data environment."""

from __future__ import annotations

import uuid

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url

from rosalind_retrieval.application.ports import DataEnvironment

__all__ = ["ControlEnvironmentResolver", "EnvironmentNotFoundError"]


class EnvironmentNotFoundError(LookupError):
    """No active environment is registered for the account."""


class ControlEnvironmentResolver:
    def __init__(
        self,
        *,
        control_database_url: str,
        database_admin_url: str,
        engine: Engine | None = None,
    ) -> None:
        self._engine = engine or create_engine(control_database_url, pool_pre_ping=True)
        self._admin_url = make_url(database_admin_url)

    def resolve(self, account_id: uuid.UUID) -> DataEnvironment:
        with self._engine.connect() as connection:
            row = connection.execute(
                text(
                    "SELECT environment_id, database_name "
                    "FROM control.environments "
                    "WHERE user_id = :account_id AND status = 'active' "
                    "ORDER BY created_at LIMIT 1"
                ),
                {"account_id": account_id},
            ).first()
        if row is None:
            raise EnvironmentNotFoundError(str(account_id))
        environment_id = row[0]
        database_name = str(row[1])
        database_url = self._admin_url.set(database=database_name).render_as_string(
            hide_password=False
        )
        return DataEnvironment(id=environment_id, database_url=database_url)
