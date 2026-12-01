"""Resolve user environments from the control-plane registry.

Local development uses the administrative connection's credentials against the
registered database name. Production deployments must resolve credentials via
the secrets manager referenced by ``credentials_secret_ref``; that is a
separate adapter. The control plane never stores plaintext credentials.
"""

from __future__ import annotations

import uuid

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url

from rosalind_database_management.application.ports.environments import (
    ResolvedEnvironment,
)


class EnvironmentNotFoundError(LookupError):
    """No environment registry entry exists for the requested id."""


class ControlEnvironmentResolver:
    def __init__(
        self,
        *,
        control_database_url: str,
        admin_database_url: str,
        engine: Engine | None = None,
    ) -> None:
        self._engine = engine or create_engine(control_database_url)
        self._admin_url = make_url(admin_database_url)

    def resolve(self, environment_id: uuid.UUID) -> ResolvedEnvironment:
        with self._engine.connect() as connection:
            row = (
                connection.execute(
                    text(
                        "SELECT database_name FROM control.environments "
                        "WHERE environment_id = :environment_id"
                    ),
                    {"environment_id": environment_id},
                )
                .mappings()
                .first()
            )
        if row is None:
            raise EnvironmentNotFoundError(str(environment_id))

        database_name = str(row["database_name"])
        database_url = self._admin_url.set(database=database_name).render_as_string(
            hide_password=False
        )
        return ResolvedEnvironment(
            environment_id=environment_id,
            database_name=database_name,
            database_url=database_url,
        )
