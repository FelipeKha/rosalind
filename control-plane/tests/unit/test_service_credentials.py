from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from typing import Any, cast

import pytest

from rosalind_control_plane.adapters.outbound.service_credentials import (
    ServiceRoleCredentialProvisioner,
)
from rosalind_control_plane.application.ports.provisioning import (
    DatabaseAdmin,
    EnvironmentRegistry,
)


class FakeAdmin:
    def __init__(self) -> None:
        self.roles: dict[str, str] = {}
        self.grants: dict[str, Mapping[str, Sequence[str]]] = {}
        self.connect_roles: dict[str, tuple[str, ...]] = {}

    def create_login_role(self, name: str, password: str) -> None:
        self.roles[name] = password

    def grant_service_role(
        self,
        *,
        name: str,
        database_name: str,
        grants: Mapping[str, Sequence[str]],
    ) -> None:
        self.grants[name] = grants

    def configure_database_connect(
        self, *, database_name: str, roles: Sequence[str]
    ) -> None:
        self.connect_roles[database_name] = tuple(roles)

    def drop_login_role(self, name: str) -> None:
        self.roles.pop(name, None)


class FakeRegistry:
    def __init__(self) -> None:
        self.credentials: dict[tuple[uuid.UUID, str], dict[str, Any]] = {}

    def register_service_credential(
        self,
        *,
        environment_id: uuid.UUID,
        service: str,
        role_name: str,
        secret_ref: str,
    ) -> None:
        self.credentials[(environment_id, service)] = {
            "role_name": role_name,
            "secret_ref": secret_ref,
        }

    def list_service_role_names(self, environment_id: uuid.UUID) -> tuple[str, ...]:
        return tuple(
            value["role_name"]
            for (env_id, _service), value in self.credentials.items()
            if env_id == environment_id
        )


class FakeSecrets:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def put(self, reference: str, value: str) -> None:
        self.values[reference] = value

    def get(self, reference: str) -> str:
        return self.values[reference]

    def delete(self, reference: str) -> None:
        self.values.pop(reference, None)


def _provisioner() -> tuple[
    ServiceRoleCredentialProvisioner, FakeAdmin, FakeRegistry, FakeSecrets
]:
    admin = FakeAdmin()
    registry = FakeRegistry()
    secrets = FakeSecrets()
    provisioner = ServiceRoleCredentialProvisioner(
        database_admin=cast(DatabaseAdmin, admin),
        registry=cast(EnvironmentRegistry, registry),
        secrets=secrets,
    )
    return provisioner, admin, registry, secrets


def test_provision_includes_read_only_retrieval_role() -> None:
    provisioner, admin, registry, secrets = _provisioner()
    environment_id = uuid.uuid4()

    provisioner.provision(environment_id=environment_id, database_name="env_a")

    assert registry.credentials[(environment_id, "retrieval")]["role_name"] == (
        f"r_{environment_id.hex}_retrieval"
    )
    retrieval_role = f"r_{environment_id.hex}_retrieval"
    assert admin.grants[retrieval_role] == {
        "source": ("SELECT",),
        "content": ("SELECT",),
        "indexing": ("SELECT",),
    }
    assert secrets.values[f"env/{environment_id}/retrieval"]


def test_provision_service_only_touches_requested_role() -> None:
    provisioner, admin, registry, secrets = _provisioner()
    environment_id = uuid.uuid4()

    provisioner.provision_service(
        environment_id=environment_id,
        database_name="env_a",
        service="retrieval",
    )

    assert set(admin.roles) == {f"r_{environment_id.hex}_retrieval"}
    assert set(registry.credentials) == {(environment_id, "retrieval")}
    assert set(secrets.values) == {f"env/{environment_id}/retrieval"}


def test_provision_service_rejects_unknown_service() -> None:
    provisioner, _, _, _ = _provisioner()
    with pytest.raises(ValueError):
        provisioner.provision_service(
            environment_id=uuid.uuid4(),
            database_name="env_a",
            service="not-a-service",
        )
