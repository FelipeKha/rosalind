"""Ports for provisioning a new user data environment."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol


class DatabaseAdmin(Protocol):
    def database_exists(self, name: str) -> bool: ...

    def create_database(self, name: str) -> None: ...

    def ensure_extension(self, name: str, extension: str) -> None: ...

    def create_login_role(self, name: str, password: str) -> None: ...

    def grant_service_role(
        self,
        *,
        name: str,
        database_name: str,
        grants: Mapping[str, Sequence[str]],
    ) -> None: ...

    def configure_database_connect(
        self, *, database_name: str, roles: Sequence[str]
    ) -> None: ...

    def drop_login_role(self, name: str) -> None: ...


class ServiceRoleProvisioner(Protocol):
    """Create per-service login roles and record their secret references."""

    def provision(self, *, environment_id: uuid.UUID, database_name: str) -> None: ...

    def deprovision(self, *, environment_id: uuid.UUID) -> None: ...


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

    def register_service_credential(
        self,
        *,
        environment_id: uuid.UUID,
        service: str,
        role_name: str,
        secret_ref: str,
    ) -> None: ...

    def list_service_role_names(self, environment_id: uuid.UUID) -> tuple[str, ...]:
        """Return every provisioned service role name for an environment."""

    def register_source_credential(
        self,
        *,
        environment_id: uuid.UUID,
        account_id: uuid.UUID,
        mailbox_address: str,
        stalwart_app_password_id: str | None,
        secret_ref: str,
    ) -> None: ...


class MigrationApplier(Protocol):
    def apply(self, environment_id: uuid.UUID) -> None:
        """Apply every required schema migration; raise on failure."""


@dataclass(frozen=True, slots=True)
class RegisteredSourceCredential:
    mailbox_address: str
    stalwart_app_password_id: str | None
    secret_ref: str


class SourceCredentialRegistry(Protocol):
    def register_source_credential(
        self,
        *,
        environment_id: uuid.UUID,
        account_id: uuid.UUID,
        mailbox_address: str,
        stalwart_app_password_id: str | None,
        secret_ref: str,
    ) -> None: ...

    def get_source_credential(
        self, environment_id: uuid.UUID, account_id: uuid.UUID
    ) -> RegisteredSourceCredential | None: ...
