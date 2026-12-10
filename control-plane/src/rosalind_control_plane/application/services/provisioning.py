"""Provision a new user data environment.

The environment is not exposed to application workers until its required
migrations have been applied and validated. The same migration definitions used
for existing environments are used here through the injected applier.
"""

from __future__ import annotations

import re
import uuid

from rosalind_control_plane.application.ports.provisioning import (
    DatabaseAdmin,
    EnvironmentRegistry,
    MigrationApplier,
    ServiceRoleProvisioner,
)
from rosalind_control_plane.domain.control import EnvironmentStatus

_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")


class ProvisioningError(RuntimeError):
    """Environment provisioning could not be completed."""


class ProvisioningService:
    def __init__(
        self,
        *,
        database_admin: DatabaseAdmin,
        registry: EnvironmentRegistry,
        applier: MigrationApplier,
        database_prefix: str,
        deployment_type: str,
        postgres_cluster_id: str,
        region: str | None,
        credentials_secret_ref: str,
        extensions: tuple[str, ...] = (),
        service_roles: ServiceRoleProvisioner | None = None,
    ) -> None:
        self._database_admin = database_admin
        self._registry = registry
        self._applier = applier
        self._database_prefix = database_prefix
        self._deployment_type = deployment_type
        self._postgres_cluster_id = postgres_cluster_id
        self._region = region
        self._credentials_secret_ref = credentials_secret_ref
        self._extensions = extensions
        self._service_roles = service_roles

    def provision(self, *, name: str, user_id: uuid.UUID | None = None) -> uuid.UUID:
        if not _NAME_PATTERN.match(name):
            raise ProvisioningError(
                f"invalid environment name {name!r}: expected [a-z][a-z0-9_]*"
            )

        database_name = f"{self._database_prefix}{name}"
        environment_id = uuid.uuid4()

        if not self._database_admin.database_exists(database_name):
            self._database_admin.create_database(database_name)
        for extension in self._extensions:
            self._database_admin.ensure_extension(database_name, extension)

        self._registry.register(
            environment_id=environment_id,
            user_id=user_id,
            deployment_type=self._deployment_type,
            postgres_cluster_id=self._postgres_cluster_id,
            database_name=database_name,
            region=self._region,
            credentials_secret_ref=self._credentials_secret_ref,
            status=EnvironmentStatus.PROVISIONING.value,
        )

        try:
            self._applier.apply(environment_id)
        except Exception as exc:
            self._registry.set_status(
                environment_id, EnvironmentStatus.UNAVAILABLE.value
            )
            raise ProvisioningError(
                f"migrations failed for environment {environment_id}"
            ) from exc

        if self._service_roles is not None:
            try:
                self._service_roles.provision(
                    environment_id=environment_id, database_name=database_name
                )
            except Exception as exc:
                self._registry.set_status(
                    environment_id, EnvironmentStatus.UNAVAILABLE.value
                )
                raise ProvisioningError(
                    f"service roles failed for environment {environment_id}"
                ) from exc

        self._registry.set_status(environment_id, EnvironmentStatus.ACTIVE.value)
        return environment_id

    def deprovision(self, *, environment_id: uuid.UUID) -> None:
        if self._service_roles is not None:
            self._service_roles.deprovision(environment_id=environment_id)
        self._registry.set_status(environment_id, EnvironmentStatus.DELETED.value)
