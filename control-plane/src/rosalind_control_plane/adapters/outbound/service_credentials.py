"""Provision per-service, per-environment PostgreSQL login roles.

Each runtime service connects with its own role scoped to one user environment.
Roles are cluster-wide, so they are named per environment+service and granted
only the schemas that service owns or may read. Passwords are written to the
secret store; the control registry records only the role name and secret ref.
"""

from __future__ import annotations

import secrets as _token
import uuid
from collections.abc import Mapping, Sequence

from rosalind_control_plane.application.ports.provisioning import (
    DatabaseAdmin,
    EnvironmentRegistry,
)
from rosalind_control_plane.application.ports.secrets import SecretStore

__all__ = ["ServiceRoleCredentialProvisioner"]

# Table privileges per service. Sequences are always granted by the admin
# adapter for the listed schemas.
_RUNTIME_GRANTS: dict[str, Mapping[str, Sequence[str]]] = {
    "source_integration": {
        "source": ("SELECT", "INSERT", "UPDATE", "DELETE"),
    },
    "content_processing": {
        "source": ("SELECT",),
        "content": ("SELECT", "INSERT", "UPDATE", "DELETE"),
    },
    "indexing": {
        "source": ("SELECT",),
        "content": ("SELECT",),
        "indexing": ("SELECT", "INSERT", "UPDATE", "DELETE"),
    },
    "reconciliation": {
        "source": ("SELECT",),
        "content": ("SELECT",),
        "indexing": ("SELECT",),
    },
}


class ServiceRoleCredentialProvisioner:
    def __init__(
        self,
        *,
        database_admin: DatabaseAdmin,
        registry: EnvironmentRegistry,
        secrets: SecretStore,
    ) -> None:
        self._database_admin = database_admin
        self._registry = registry
        self._secrets = secrets

    def provision(self, *, environment_id: uuid.UUID, database_name: str) -> None:
        for service, grants in _RUNTIME_GRANTS.items():
            role_name = _role_name(environment_id, service)
            secret_ref = _secret_ref(environment_id, service)
            password = _token.token_urlsafe(32)
            self._database_admin.create_login_role(role_name, password)
            self._database_admin.grant_service_role(
                name=role_name,
                database_name=database_name,
                grants=grants,
            )
            self._secrets.put(secret_ref, password)
            self._registry.register_service_credential(
                environment_id=environment_id,
                service=service,
                role_name=role_name,
                secret_ref=secret_ref,
            )

    def deprovision(self, *, environment_id: uuid.UUID) -> None:
        for service in _RUNTIME_GRANTS:
            self._database_admin.drop_login_role(_role_name(environment_id, service))
            self._secrets.delete(_secret_ref(environment_id, service))


def _role_name(environment_id: uuid.UUID, service: str) -> str:
    return f"r_{environment_id.hex}_{service}"


def _secret_ref(environment_id: uuid.UUID, service: str) -> str:
    return f"env/{environment_id}/{service}"
