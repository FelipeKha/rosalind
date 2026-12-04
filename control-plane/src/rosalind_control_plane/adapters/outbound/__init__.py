"""Outbound adapters: persistence, environment catalog, Alembic execution."""

from __future__ import annotations

from rosalind_control_plane.adapters.outbound.advisory_lock import (
    AdvisoryLock,
    AdvisoryLockTimeout,
    acquire_migration_lock,
    migration_lock_key,
)
from rosalind_control_plane.adapters.outbound.alembic_runner import (
    AlembicRevisionCatalog,
    AlembicRunner,
)
from rosalind_control_plane.adapters.outbound.control_environments import (
    ControlEnvironmentResolver,
    EnvironmentNotFoundError,
)
from rosalind_control_plane.adapters.outbound.control_mail_environments import (
    ControlMailEnvironmentRegistry,
)
from rosalind_control_plane.adapters.outbound.control_registry import (
    ControlEnvironmentRegistry,
)
from rosalind_control_plane.adapters.outbound.control_signups import (
    ControlSignupRepository,
)
from rosalind_control_plane.adapters.outbound.docker_runtime import (
    DockerRuntimeProvisioner,
)
from rosalind_control_plane.adapters.outbound.environment_catalog import (
    DirectoryEnvironmentCatalog,
)
from rosalind_control_plane.adapters.outbound.executor_applier import (
    ExecutorMigrationApplier,
)
from rosalind_control_plane.adapters.outbound.file_secrets import FileSecretStore
from rosalind_control_plane.adapters.outbound.mail_persistence import (
    PostgresS3MailPersistenceProvisioner,
)
from rosalind_control_plane.adapters.outbound.postgres_admin import (
    PostgresDatabaseAdmin,
)
from rosalind_control_plane.adapters.outbound.s3_admin import S3BucketAdmin
from rosalind_control_plane.adapters.outbound.schema_preflight import (
    SchemaValidationError,
    ensure_service_schema,
    verify_revision,
)
from rosalind_control_plane.adapters.outbound.stalwart_plan import (
    StalwartPlanRenderer,
)

__all__ = [
    "AdvisoryLock",
    "AdvisoryLockTimeout",
    "AlembicRevisionCatalog",
    "AlembicRunner",
    "ControlEnvironmentRegistry",
    "ControlEnvironmentResolver",
    "ControlMailEnvironmentRegistry",
    "ControlSignupRepository",
    "DirectoryEnvironmentCatalog",
    "DockerRuntimeProvisioner",
    "EnvironmentNotFoundError",
    "ExecutorMigrationApplier",
    "FileSecretStore",
    "PostgresDatabaseAdmin",
    "PostgresS3MailPersistenceProvisioner",
    "S3BucketAdmin",
    "SchemaValidationError",
    "StalwartPlanRenderer",
    "acquire_migration_lock",
    "ensure_service_schema",
    "migration_lock_key",
    "verify_revision",
]
