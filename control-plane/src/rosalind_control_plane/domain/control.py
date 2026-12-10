"""Control-plane domain value objects.

The control plane stores the environment registry, immutable release manifests
and migration run records. It never stores user content. The actual schema
revision always lives in the target database's Alembic version table; the run
records here are operational status only.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import StrEnum


class DeploymentType(StrEnum):
    ROSALIND = "rosalind"
    USER_CONTROLLED = "user_controlled"
    LOCAL = "local"


class EnvironmentStatus(StrEnum):
    PROVISIONING = "provisioning"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    MIGRATING = "migrating"
    DELETING = "deleting"
    DELETED = "deleted"
    UNAVAILABLE = "unavailable"


class ReleaseStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"


class MigrationRunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BLOCKED = "blocked"
    SKIPPED = "skipped"


@dataclass(frozen=True, slots=True)
class Environment:
    environment_id: uuid.UUID
    user_id: uuid.UUID | None
    deployment_type: DeploymentType
    postgres_cluster_id: str
    database_name: str
    region: str | None
    credentials_secret_ref: str
    status: EnvironmentStatus
