"""Outbound adapters: persistence, environment catalog, Alembic execution."""

from __future__ import annotations

from rosalind_database_management.adapters.outbound.advisory_lock import (
    AdvisoryLock,
    AdvisoryLockTimeout,
    acquire_migration_lock,
    migration_lock_key,
)
from rosalind_database_management.adapters.outbound.alembic_runner import (
    AlembicRevisionCatalog,
    AlembicRunner,
)
from rosalind_database_management.adapters.outbound.control_environments import (
    ControlEnvironmentResolver,
    EnvironmentNotFoundError,
)
from rosalind_database_management.adapters.outbound.control_registry import (
    ControlEnvironmentRegistry,
)
from rosalind_database_management.adapters.outbound.environment_catalog import (
    DirectoryEnvironmentCatalog,
)
from rosalind_database_management.adapters.outbound.executor_applier import (
    ExecutorMigrationApplier,
)
from rosalind_database_management.adapters.outbound.postgres_admin import (
    PostgresDatabaseAdmin,
)
from rosalind_database_management.adapters.outbound.schema_preflight import (
    SchemaValidationError,
    ensure_service_schema,
    verify_revision,
)

__all__ = [
    "AdvisoryLock",
    "AdvisoryLockTimeout",
    "AlembicRevisionCatalog",
    "AlembicRunner",
    "ControlEnvironmentRegistry",
    "ControlEnvironmentResolver",
    "DirectoryEnvironmentCatalog",
    "EnvironmentNotFoundError",
    "ExecutorMigrationApplier",
    "PostgresDatabaseAdmin",
    "SchemaValidationError",
    "acquire_migration_lock",
    "ensure_service_schema",
    "migration_lock_key",
    "verify_revision",
]
