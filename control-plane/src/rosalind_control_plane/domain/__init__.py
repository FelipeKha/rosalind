"""Control-plane domain value objects."""

from __future__ import annotations

from rosalind_control_plane.domain.control import (
    DeploymentType,
    Environment,
    EnvironmentStatus,
    MigrationRunStatus,
    ReleaseStatus,
)
from rosalind_control_plane.domain.mail import (
    MailEnvironment,
    MailEnvironmentStatus,
    MalformedTransitionError,
    RuntimeType,
    can_transition,
    validate_transition,
)

__all__ = [
    "DeploymentType",
    "Environment",
    "EnvironmentStatus",
    "MalformedTransitionError",
    "MailEnvironment",
    "MailEnvironmentStatus",
    "MigrationRunStatus",
    "ReleaseStatus",
    "RuntimeType",
    "can_transition",
    "validate_transition",
]
