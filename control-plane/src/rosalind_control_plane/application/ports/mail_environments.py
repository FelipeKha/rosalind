"""Ports for the per-user mail environment registry.

The registry is authoritative for environment lifecycle and routing metadata.
Adapters translate stored rows into domain values; application code never sees
SQLAlchemy or Docker types.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from rosalind_control_plane.domain.mail import (
    MailEnvironment,
    MailEnvironmentStatus,
    RuntimeType,
)

__all__ = [
    "MailEnvironmentRegistry",
    "ProvisioningDetails",
]


@dataclass(frozen=True, slots=True)
class ProvisioningDetails:
    """Runtime and persistence references discovered during provisioning.

    Every field is an internal reference or locator. Secret *values* are never
    stored here, only references to the secret store.
    """

    runtime_ref: str | None = None
    private_endpoint: str | None = None
    lmtp_host: str | None = None
    lmtp_port: int | None = None
    volume_ref: str | None = None
    postgres_cluster_id: str | None = None
    database_name: str | None = None
    database_secret_ref: str | None = None
    s3_bucket: str | None = None
    s3_secret_ref: str | None = None
    object_prefix: str | None = None
    config_ref: str | None = None
    config_version: int | None = None


class MailEnvironmentRegistry(Protocol):
    def create(
        self,
        *,
        account_id: uuid.UUID,
        provisioning_operation_id: str,
        runtime_type: RuntimeType = RuntimeType.DOCKER,
    ) -> MailEnvironment:
        """Create a ``requested`` environment, idempotently per operation id."""

    def get(self, environment_id: uuid.UUID) -> MailEnvironment:
        """Return an environment or raise ``LookupError``."""

    def find_live_for_account(self, account_id: uuid.UUID) -> MailEnvironment | None:
        """Return the account's non-deleted environment, if any."""

    def list_ready(self) -> tuple[MailEnvironment, ...]:
        """Return environments whose lifecycle state is ``ready``."""

    def get_by_operation_id(
        self, provisioning_operation_id: str
    ) -> MailEnvironment | None:
        """Return the environment created for an idempotency key, if any."""

    def update_details(
        self, environment_id: uuid.UUID, details: ProvisioningDetails
    ) -> None:
        """Store runtime/persistence references discovered during provisioning."""

    def update_status(
        self,
        environment_id: uuid.UUID,
        status: MailEnvironmentStatus,
        *,
        failure_code: str | None = None,
        failure_message: str | None = None,
    ) -> None:
        """Persist a lifecycle transition; callers validate transitions first."""

    def record_readiness(
        self, environment_id: uuid.UUID, *, ok: bool, at: datetime
    ) -> None:
        """Record the most recent readiness probe result."""
