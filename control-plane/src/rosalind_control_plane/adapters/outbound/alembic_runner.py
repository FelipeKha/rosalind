"""Programmatic Alembic execution against a supplied connection.

All service migration environments must accept ``config.attributes["connection"]``
so the runner can hold the database advisory lock on the same session that
executes the migration (see the migration-management design). This adapter only
covers inspection and upgrade; locking and orchestration live in activities.
"""

from __future__ import annotations

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util.exc import CommandError
from sqlalchemy.engine import Connection

from rosalind_control_plane.application.ports.migration_environment import (
    EnvironmentCatalog,
    MigrationEnvironment,
)
from rosalind_control_plane.domain.manifest import ManifestError


class AlembicRunner:
    def __init__(self, environment: MigrationEnvironment) -> None:
        self._environment = environment

    def _config(self) -> Config:
        config = Config()
        config.set_main_option(
            "script_location", str(self._environment.script_location)
        )
        return config

    def has_revision(self, revision: str) -> bool:
        script = ScriptDirectory.from_config(self._config())
        try:
            script.get_revision(revision)
        except CommandError:
            return False
        except KeyError:
            return False
        return True

    def current_heads(self, connection: Connection) -> tuple[str, ...]:
        context = MigrationContext.configure(
            connection,
            opts={
                "version_table": "alembic_version",
                "version_table_schema": self._environment.version_table_schema,
            },
        )
        return context.get_current_heads()

    def upgrade(self, connection: Connection, revision: str) -> None:
        if revision != "head" and not self.has_revision(revision):
            raise ManifestError(
                f"{self._environment.key}: unknown target revision {revision!r}"
            )
        config = self._config()
        config.attributes["connection"] = connection
        command.upgrade(config, revision)


class AlembicRevisionCatalog:
    """Answer revision-existence questions for any registered environment."""

    def __init__(self, catalog: EnvironmentCatalog) -> None:
        self._catalog = catalog

    def has_revision(self, environment_key: str, revision: str) -> bool:
        environment = self._catalog.get(environment_key)
        return AlembicRunner(environment).has_revision(revision)
