"""Resolve a user's data environment from the shared control registry."""

from __future__ import annotations

import uuid

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url

from rosalind_content_processing.application.ports.environments import (
    DataEnvironment,
)
from rosalind_content_processing.config import settings


class EnvironmentNotFoundError(LookupError):
    pass


class EnvironmentNotActiveError(RuntimeError):
    pass


class ControlEnvironmentResolver:
    def __init__(
        self,
        *,
        control_database_url: str,
        admin_database_url: str,
        object_prefix_template: str = "envs/{environment_id}",
        secret_namespace_template: str = "rosalind/env/{environment_id}",
        engine: Engine | None = None,
    ) -> None:
        self._engine = engine or create_engine(control_database_url)
        self._admin_url = make_url(admin_database_url)
        self._object_prefix_template = object_prefix_template
        self._secret_namespace_template = secret_namespace_template

    def resolve(self, environment_id: uuid.UUID) -> DataEnvironment:
        with self._engine.connect() as connection:
            row = (
                connection.execute(
                    text(
                        "SELECT database_name, status FROM control.environments "
                        "WHERE environment_id = :environment_id"
                    ),
                    {"environment_id": environment_id},
                )
                .mappings()
                .first()
            )
        if row is None:
            raise EnvironmentNotFoundError(str(environment_id))
        if row["status"] != "active":
            raise EnvironmentNotActiveError(
                f"environment {environment_id} is {row['status']!r}, not active"
            )
        database_name = str(row["database_name"])
        database_url = self._admin_url.set(database=database_name).render_as_string(
            hide_password=False
        )
        return DataEnvironment(
            id=environment_id,
            name=database_name,
            database_url=database_url,
            object_prefix=self._object_prefix_template.format(
                environment_id=environment_id
            ),
            secret_namespace=self._secret_namespace_template.format(
                environment_id=environment_id
            ),
        )


def build_environment_resolver() -> ControlEnvironmentResolver:
    return ControlEnvironmentResolver(
        control_database_url=settings.control_database_url,
        admin_database_url=settings.database_admin_url,
    )
