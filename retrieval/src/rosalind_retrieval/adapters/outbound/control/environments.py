"""Resolve an account to its active per-user data environment.

The environment lookup is owned by the shared identity package; this adapter
only turns the resolved environment locator into a service-specific database
URL. Credentials come from the deployment's administrative connection for now
and are never returned to clients.
"""

from __future__ import annotations

import uuid

from rosalind_identity import EnvironmentNotFoundError as SharedEnvironmentNotFound
from rosalind_identity.adapters.outbound.control_postgres import (
    ControlEnvironmentRepository,
)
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
        self._repository = ControlEnvironmentRepository(
            control_database_url=control_database_url,
            engine=engine,
        )
        self._admin_url = make_url(database_admin_url)

    def resolve(self, account_id: uuid.UUID) -> DataEnvironment:
        try:
            environment = self._repository.resolve_for_account(account_id)
        except SharedEnvironmentNotFound as exc:
            raise EnvironmentNotFoundError(str(account_id)) from exc

        database_url = self._admin_url.set(
            database=environment.database_locator
        ).render_as_string(hide_password=False)
        return DataEnvironment(id=environment.environment_id, database_url=database_url)
