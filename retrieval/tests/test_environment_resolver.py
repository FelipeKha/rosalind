from __future__ import annotations

import uuid

import pytest
from rosalind_identity import EnvironmentNotFoundError as SharedEnvironmentNotFound
from rosalind_identity.domain.models import ResolvedEnvironment, ServiceCredential

from rosalind_retrieval.adapters.outbound.control.environments import (
    ControlEnvironmentResolver,
    EnvironmentCredentialError,
    EnvironmentNotFoundError,
)

ENVIRONMENT_ID = uuid.uuid4()
ACCOUNT_ID = uuid.uuid4()


class FakeRepository:
    def __init__(
        self,
        *,
        environment: ResolvedEnvironment | None = None,
        credential: ServiceCredential | None = None,
    ) -> None:
        self._environment = environment
        self._credential = credential

    def resolve_for_account(self, account_id: uuid.UUID) -> ResolvedEnvironment:
        if self._environment is None:
            raise SharedEnvironmentNotFound(str(account_id))
        return self._environment

    def resolve_service_credential(
        self, environment_id: uuid.UUID, service: str
    ) -> ServiceCredential | None:
        return self._credential


class FakeSecrets:
    def __init__(self, values: dict[str, str]) -> None:
        self._values = values

    def get_secret(self, reference: str) -> str:
        return self._values[reference]


def _environment() -> ResolvedEnvironment:
    return ResolvedEnvironment(
        environment_id=ENVIRONMENT_ID,
        deployment_type="local",
        database_locator="rosalind_env_a",
        secret_ref="env/a",
    )


def _resolver(
    *,
    mode: str = "service",
    repository: FakeRepository | None = None,
    secrets: dict[str, str] | None = None,
) -> ControlEnvironmentResolver:
    return ControlEnvironmentResolver(
        control_database_url="postgresql+psycopg://unused",
        database_admin_url="postgresql+psycopg://admin:admin@db:5432/postgres",
        database_credential_mode=mode,
        database_host="tenant-db",
        database_port=6543,
        database_sslmode="verify-full",
        repository=repository
        or FakeRepository(
            environment=_environment(),
            credential=ServiceCredential(
                role_name="r_env_a_retrieval", secret_ref="env/a/retrieval"
            ),
        ),
        secret_provider=FakeSecrets(
            secrets if secrets is not None else {"env/a/retrieval": "s3cret"}
        ),
    )


def test_service_mode_builds_tenant_role_url() -> None:
    resolved = _resolver().resolve(ACCOUNT_ID)

    assert resolved.id == ENVIRONMENT_ID
    assert "r_env_a_retrieval" in resolved.database_url
    assert "s3cret" in resolved.database_url
    assert "tenant-db:6543" in resolved.database_url
    assert "rosalind_env_a" in resolved.database_url
    assert "sslmode=verify-full" in resolved.database_url
    assert resolved.credential_version.startswith("r_env_a_retrieval:")


def test_credential_version_changes_when_password_rotates() -> None:
    first = _resolver(secrets={"env/a/retrieval": "one"}).resolve(ACCOUNT_ID)
    second = _resolver(secrets={"env/a/retrieval": "two"}).resolve(ACCOUNT_ID)

    assert first.credential_version != second.credential_version


def test_missing_service_credential_fails_closed() -> None:
    resolver = _resolver(
        repository=FakeRepository(environment=_environment(), credential=None)
    )
    with pytest.raises(EnvironmentCredentialError):
        resolver.resolve(ACCOUNT_ID)


def test_missing_secret_fails_closed() -> None:
    resolver = _resolver(secrets={})
    with pytest.raises(EnvironmentCredentialError):
        resolver.resolve(ACCOUNT_ID)


def test_missing_environment_fails_closed() -> None:
    resolver = _resolver(repository=FakeRepository(environment=None))
    with pytest.raises(EnvironmentNotFoundError):
        resolver.resolve(ACCOUNT_ID)


def test_admin_mode_uses_administrative_url() -> None:
    resolved = _resolver(mode="admin").resolve(ACCOUNT_ID)

    assert "admin:admin@db:5432" in resolved.database_url
    assert "rosalind_env_a" in resolved.database_url
    assert resolved.credential_version == "admin"
