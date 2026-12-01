"""Schema bootstrap and post-migration revision validation.

Per-service schemas must exist before Alembic can create its version table
there. Provisioning creates them; this preflight is also run under the database
migration lock so an existing database that has never seen a service is handled
consistently.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection

from rosalind_database_management.adapters.outbound.alembic_runner import AlembicRunner
from rosalind_database_management.application.ports.migration_environment import (
    MigrationEnvironment,
)


class SchemaValidationError(RuntimeError):
    """The target schema did not reach the expected revision."""


def ensure_service_schema(connection: Connection, schema: str) -> None:
    connection.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))


def verify_revision(
    connection: Connection,
    environment: MigrationEnvironment,
    expected_revision: str,
) -> None:
    heads = AlembicRunner(environment).current_heads(connection)
    if heads != (expected_revision,):
        raise SchemaValidationError(
            f"{environment.key}: expected revision {expected_revision!r}, "
            f"found {heads!r}"
        )
