"""Workflow/activity payload contracts.

Workflows carry only release ids, environment ids, service names and target
revisions. Never database credentials, connection strings or user content.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from rosalind_database_management.domain.manifest import ManifestComponent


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
