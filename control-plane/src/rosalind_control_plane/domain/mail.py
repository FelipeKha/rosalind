"""Per-user mail environment lifecycle.

A mail environment is one isolated Stalwart pod backed by its own PostgreSQL
database and S3 bucket. The control plane owns the authoritative lifecycle; the
runtime (initially Docker) is an implementation detail reached through a port.

The state machine is deliberately small and fail-closed: a routing decision may
only succeed for a ``ready`` environment.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

__all__ = [
    "CURRENT_MAIL_CONFIG_VERSION",
    "MalformedTransitionError",
    "MailEnvironment",
    "MailEnvironmentStatus",
    "RuntimeType",
    "can_transition",
    "validate_transition",
]

#: Version of the rendered Stalwart plan. Bump this whenever the plan changes so
#: the reconciler re-applies it to environments that are already ``ready``.
CURRENT_MAIL_CONFIG_VERSION: int = 5


class RuntimeType(StrEnum):
    DOCKER = "docker"


class MailEnvironmentStatus(StrEnum):
    REQUESTED = "requested"
    PROVISIONING = "provisioning"
    READY = "ready"
    SUSPENDED = "suspended"
    DELETING = "deleting"
    DELETED = "deleted"
    FAILED = "failed"


_ALLOWED_TRANSITIONS: dict[MailEnvironmentStatus, frozenset[MailEnvironmentStatus]] = {
    MailEnvironmentStatus.REQUESTED: frozenset(
        {
            MailEnvironmentStatus.PROVISIONING,
            MailEnvironmentStatus.FAILED,
            MailEnvironmentStatus.DELETED,
        }
    ),
    MailEnvironmentStatus.PROVISIONING: frozenset(
        {
            MailEnvironmentStatus.READY,
            MailEnvironmentStatus.FAILED,
        }
    ),
    MailEnvironmentStatus.READY: frozenset(
        {
            MailEnvironmentStatus.SUSPENDED,
            MailEnvironmentStatus.DELETING,
            MailEnvironmentStatus.FAILED,
        }
    ),
    MailEnvironmentStatus.SUSPENDED: frozenset(
        {
            MailEnvironmentStatus.READY,
            MailEnvironmentStatus.DELETING,
            MailEnvironmentStatus.FAILED,
        }
    ),
    MailEnvironmentStatus.DELETING: frozenset(
        {
            MailEnvironmentStatus.DELETED,
            MailEnvironmentStatus.FAILED,
        }
    ),
    # A failed environment can be retried or cleaned up; it never becomes ready
    # without going through provisioning again.
    MailEnvironmentStatus.FAILED: frozenset(
        {
            MailEnvironmentStatus.PROVISIONING,
            MailEnvironmentStatus.DELETING,
        }
    ),
    MailEnvironmentStatus.DELETED: frozenset(),
}

#: Statuses that must never be routed to a user. ``ready`` is the sole
#: routable state; every other state fails closed at the gateway.
ROUTABLE_STATUSES: frozenset[MailEnvironmentStatus] = frozenset(
    {MailEnvironmentStatus.READY}
)

#: Statuses that count as "live" for the one-environment-per-account rule.
LIVE_STATUSES: frozenset[MailEnvironmentStatus] = frozenset(
    status
    for status in MailEnvironmentStatus
    if status is not MailEnvironmentStatus.DELETED
)


class MalformedTransitionError(ValueError):
    """The requested mail-environment lifecycle transition is invalid."""


def can_transition(
    current: MailEnvironmentStatus, target: MailEnvironmentStatus
) -> bool:
    return target in _ALLOWED_TRANSITIONS[current]


def validate_transition(
    current: MailEnvironmentStatus, target: MailEnvironmentStatus
) -> None:
    if not can_transition(current, target):
        raise MalformedTransitionError(
            f"cannot transition mail environment from {current.value} to {target.value}"
        )


@dataclass(frozen=True, slots=True)
class MailEnvironment:
    """A user's isolated mail environment and its provisioning metadata."""

    environment_id: uuid.UUID
    account_id: uuid.UUID
    status: MailEnvironmentStatus
    runtime_type: RuntimeType = RuntimeType.DOCKER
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
    config_version: int = 0
    provisioning_operation_id: str | None = None
    last_readiness_at: datetime | None = None
    last_readiness_ok: bool | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @property
    def is_routable(self) -> bool:
        return self.status in ROUTABLE_STATUSES
