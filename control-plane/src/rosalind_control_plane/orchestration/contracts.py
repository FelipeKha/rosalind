"""Workflow/activity payload contracts.

Workflows carry only release ids, environment ids, service names and target
revisions. Never database credentials, connection strings or user content.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from rosalind_control_plane.domain.manifest import ManifestComponent


@dataclass(frozen=True, slots=True)
class EnvironmentMigrationInput:
    release_id: str
    environment_id: uuid.UUID
    components: tuple[ManifestComponent, ...]


@dataclass(frozen=True, slots=True)
class ComponentOutcome:
    name: str
    previous_revision: str | None
    target_revision: str
    status: str


@dataclass(frozen=True, slots=True)
class EnvironmentMigrationOutcome:
    environment_id: uuid.UUID
    status: str
    components: tuple[ComponentOutcome, ...]
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True, slots=True)
class ReleaseInput:
    release_id: str
    environment_ids: tuple[uuid.UUID, ...]
    components: tuple[ManifestComponent, ...]


@dataclass(frozen=True, slots=True)
class ReleaseOutcome:
    release_id: str
    status: str
    environments: tuple[EnvironmentMigrationOutcome, ...]


@dataclass(frozen=True, slots=True)
class MailProvisionInput:
    account_id: uuid.UUID
    operation_id: str
    domain: str
    username: str
    issuer_url: str
    audience: str
    claim_username: str = "preferred_username"


@dataclass(frozen=True, slots=True)
class MailLifecycleInput:
    environment_id: uuid.UUID
    purge_data: bool = False


@dataclass(frozen=True, slots=True)
class MailEnvironmentOutcome:
    environment_id: uuid.UUID | None
    status: str
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True, slots=True)
class EnsureDataEnvironmentInput:
    account_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class EnsureDataEnvironmentOutcome:
    environment_id: uuid.UUID
    database_name: str


@dataclass(frozen=True, slots=True)
class EnsureSourceCredentialInput:
    account_id: uuid.UUID
    environment_id: uuid.UUID
    mail_address: str


@dataclass(frozen=True, slots=True)
class EnsureSourceCredentialOutcome:
    mail_environment_id: uuid.UUID
    status: str


@dataclass(frozen=True, slots=True)
class StartSourceSyncInput:
    account_id: uuid.UUID
    environment_id: uuid.UUID
    poll_seconds: int = 300


@dataclass(frozen=True, slots=True)
class StartSourceSyncOutcome:
    status: str


@dataclass(frozen=True, slots=True)
class PrepareIngestionInput:
    account_id: uuid.UUID
    mail_address: str
    poll_seconds: int = 300


@dataclass(frozen=True, slots=True)
class PrepareIngestionOutcome:
    environment_id: uuid.UUID
    mail_environment_id: uuid.UUID
    sync_status: str


@dataclass(frozen=True, slots=True)
class MailServerStatusInput:
    account_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class MailServerStatusOutcome:
    environment_status: str
    runtime_status: str
    healthy: bool
    detail: str | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True, slots=True)
class RestartMailServerInput:
    account_id: uuid.UUID
