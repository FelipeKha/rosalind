"""Execute a migration plan against one user database.

This adapter composes the resolver, catalog, advisory lock and Alembic runner.
It opens one connection, holds the per-database advisory lock for the whole
plan, migrates components sequentially in the supplied (dependency) order, and
validates each target revision.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence

from sqlalchemy import create_engine
from sqlalchemy.engine import Connection, Engine

from rosalind_database_management.adapters.outbound.advisory_lock import (
    acquire_migration_lock,
)
from rosalind_database_management.adapters.outbound.alembic_runner import AlembicRunner
from rosalind_database_management.adapters.outbound.schema_preflight import (
    SchemaValidationError,
    ensure_service_schema,
    verify_revision,
)
from rosalind_database_management.application.ports.environments import (
    EnvironmentResolver,
)
from rosalind_database_management.application.ports.migration_environment import (
    EnvironmentCatalog,
)
from rosalind_database_management.domain.manifest import (
    ManifestComponent,
    ManifestError,
    order_components,
)
from rosalind_database_management.orchestration.contracts import (
    ComponentOutcome,
    EnvironmentMigrationOutcome,
)


class EnvironmentMigrationExecutor:
    def __init__(
        self,
        *,
        resolver: EnvironmentResolver,
        catalog: EnvironmentCatalog,
        lock_timeout_seconds: float = 30.0,
        connect: Callable[[str], Engine] = create_engine,
    ) -> None:
        self._resolver = resolver
        self._catalog = catalog
        self._lock_timeout_seconds = lock_timeout_seconds
        self._connect = connect

    def migrate(
        self,
        *,
        release_id: str,
        environment_id: uuid.UUID,
        components: Sequence[ManifestComponent],
    ) -> EnvironmentMigrationOutcome:
        try:
            ordered = order_components(components)
        except ManifestError as exc:
            return EnvironmentMigrationOutcome(
                environment_id=environment_id,
                status="failed",
                components=(),
                error_code="ManifestError",
                error_message=str(exc),
            )
        resolved = self._resolver.resolve(environment_id)
        engine = self._connect(resolved.database_url)
        outcomes: list[ComponentOutcome] = []
        try:
            with engine.connect() as connection:
                with acquire_migration_lock(
                    connection,
                    database_name=resolved.database_name,
                    timeout_seconds=self._lock_timeout_seconds,
                ):
                    for component in ordered:
                        try:
                            outcome = self._migrate_component(connection, component)
                        except (ManifestError, SchemaValidationError, KeyError) as exc:
                            return EnvironmentMigrationOutcome(
                                environment_id=environment_id,
                                status="failed",
                                components=tuple(outcomes),
                                error_code=type(exc).__name__,
                                error_message=str(exc),
                            )
                        outcomes.append(outcome)
        finally:
            engine.dispose()

        return EnvironmentMigrationOutcome(
            environment_id=environment_id,
            status="succeeded",
            components=tuple(outcomes),
        )

    def _migrate_component(
        self, connection: Connection, component: ManifestComponent
    ) -> ComponentOutcome:
        environment = self._catalog.get(component.migration_environment)
        ensure_service_schema(connection, environment.version_table_schema)
        connection.commit()

        runner = AlembicRunner(environment)
        previous = runner.current_heads(connection)
        runner.upgrade(connection, component.target_revision)
        verify_revision(connection, environment, component.target_revision)
        # Alembic does not commit when given a supplied connection, and the
        # engine connection context rolls back on exit; commit each component so
        # progress is durable and visible to the next step.
        connection.commit()

        return ComponentOutcome(
            name=component.name,
            previous_revision=",".join(previous) or None,
            target_revision=component.target_revision,
            status="succeeded",
        )
