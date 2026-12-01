"""Temporal activities for running migrations.

The activity is synchronous so the Temporal worker executes the blocking
database work in a thread pool rather than on the event loop. Known validation
failures are returned as a failed outcome (no blind retry); transient connection
errors propagate so Temporal retries.
"""

from __future__ import annotations

from pathlib import Path

from temporalio import activity

from rosalind_database_management.adapters.outbound.control_environments import (
    ControlEnvironmentResolver,
)
from rosalind_database_management.adapters.outbound.environment_catalog import (
    DirectoryEnvironmentCatalog,
)
from rosalind_database_management.adapters.outbound.environment_migration import (
    EnvironmentMigrationExecutor,
)
from rosalind_database_management.config import settings
from rosalind_database_management.orchestration.contracts import (
    EnvironmentMigrationInput,
    EnvironmentMigrationOutcome,
)


@activity.defn
def migrate_environment(
    request: EnvironmentMigrationInput,
) -> EnvironmentMigrationOutcome:
    resolver = ControlEnvironmentResolver(
        control_database_url=settings.control_database_url,
        admin_database_url=settings.database_admin_url,
    )
    catalog = DirectoryEnvironmentCatalog(Path(settings.catalog_root))
    executor = EnvironmentMigrationExecutor(
        resolver=resolver,
        catalog=catalog,
        lock_timeout_seconds=settings.migration_lock_timeout_seconds,
    )
    return executor.migrate(
        release_id=request.release_id,
        environment_id=request.environment_id,
        components=request.components,
    )
