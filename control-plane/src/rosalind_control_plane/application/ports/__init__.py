"""Application ports."""

from __future__ import annotations

from rosalind_control_plane.application.ports.environments import (
    EnvironmentResolver,
    ResolvedEnvironment,
)
from rosalind_control_plane.application.ports.mail_environments import (
    MailEnvironmentRegistry,
    ProvisioningDetails,
)
from rosalind_control_plane.application.ports.mail_persistence import (
    BucketAdmin,
    MailPersistence,
    MailPersistenceProvisioner,
)
from rosalind_control_plane.application.ports.mail_runtime import (
    OneShotSpec,
    RuntimeHandle,
    RuntimeProvisioner,
    RuntimeSpec,
    RuntimeStatus,
)
from rosalind_control_plane.application.ports.migration_environment import (
    EnvironmentCatalog,
    MigrationEnvironment,
    RevisionCatalog,
)
from rosalind_control_plane.application.ports.provisioning import (
    DatabaseAdmin,
    EnvironmentRegistry,
    MigrationApplier,
)
from rosalind_control_plane.application.ports.secrets import SecretStore
from rosalind_control_plane.application.ports.signups import (
    SignupCandidate,
    SignupRepository,
)
from rosalind_control_plane.application.ports.stalwart import (
    StalwartConfigurator,
    StalwartIdentity,
    StalwartPlan,
)

__all__ = [
    "BucketAdmin",
    "DatabaseAdmin",
    "EnvironmentCatalog",
    "EnvironmentRegistry",
    "EnvironmentResolver",
    "MailEnvironmentRegistry",
    "MailPersistence",
    "MailPersistenceProvisioner",
    "MigrationApplier",
    "MigrationEnvironment",
    "OneShotSpec",
    "ProvisioningDetails",
    "ResolvedEnvironment",
    "RevisionCatalog",
    "RuntimeHandle",
    "RuntimeProvisioner",
    "RuntimeSpec",
    "RuntimeStatus",
    "SecretStore",
    "SignupCandidate",
    "SignupRepository",
    "StalwartConfigurator",
    "StalwartIdentity",
    "StalwartPlan",
]
