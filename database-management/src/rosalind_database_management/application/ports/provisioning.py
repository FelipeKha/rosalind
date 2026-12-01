"""Ports for provisioning a new user data environment."""

from __future__ import annotations

import uuid
from typing import Protocol


class DatabaseAdmin(Protocol):
    def database_exists(self, name: str) -> bool: ...

    def create_database(self, name: str) -> None: ...

    def ensure_extension(self, name: str, extension: str) -> None: ...


class EnvironmentRegistry(Protocol):
    def register(
        self,
        *,
        environment_id: uuid.UUID,
        user_id: uuid.UUID | None,
        deployment_type: str,
        postgres_cluster_id: str,
        database_name: str,
        region: str | None,
        credentials_secret_ref: str,
        status: str,
    ) -> None: ...

    def set_status(self, environment_id: uuid.UUID, status: str) -> None: ...

    def get_status(self, environment_id: uuid.UUID) -> str | None: ...


class MigrationApplier(Protocol):
    def apply(self, environment_id: uuid.UUID) -> None:
        """Apply every required schema migration; raise on failure."""
