from __future__ import annotations

import shutil
import subprocess
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, text

from rosalind_identity import (
    EnvironmentNotActiveError,
    EnvironmentNotFoundError,
    EnvironmentNotOwnedError,
)
from rosalind_identity.adapters.outbound.control_postgres import (
    ControlAccountRepository,
    ControlEnvironmentRepository,
)
from rosalind_identity.domain.models import AccountStatus

_CONTROL_DDL = """
CREATE SCHEMA control;
CREATE TABLE control.accounts (
    account_id UUID PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE control.principals (
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    account_id UUID NOT NULL REFERENCES control.accounts(account_id),
    mail_address TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (issuer, subject)
);
CREATE TABLE control.environments (
    environment_id UUID PRIMARY KEY,
    user_id UUID,
    deployment_type TEXT NOT NULL,
    postgres_cluster_id TEXT NOT NULL,
    database_name TEXT NOT NULL,
    region TEXT,
    credentials_secret_ref TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE control.environment_service_credentials (
    environment_id UUID NOT NULL
        REFERENCES control.environments(environment_id) ON DELETE CASCADE,
    service TEXT NOT NULL,
    role_name TEXT NOT NULL,
    secret_ref TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    rotated_at TIMESTAMPTZ,
    PRIMARY KEY (environment_id, service)
);
CREATE TABLE control.source_credentials (
    environment_id UUID NOT NULL
        REFERENCES control.environments(environment_id) ON DELETE CASCADE,
    account_id UUID NOT NULL,
    mailbox_address TEXT NOT NULL,
    stalwart_app_password_id TEXT,
    secret_ref TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    rotated_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    PRIMARY KEY (environment_id, account_id)
);
"""


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        result = subprocess.run(
            ["docker", "info"], capture_output=True, timeout=10, check=False
        )
    except OSError, subprocess.SubprocessError:
        return False
    return result.returncode == 0


pytestmark = pytest.mark.skipif(
    not _docker_available(), reason="Docker daemon is not available"
)


def _setup(url: str) -> None:
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text(_CONTROL_DDL))
    engine.dispose()


def _insert_environment(
    url: str,
    environment_id: uuid.UUID,
    *,
    account_id: uuid.UUID | None,
    status: str = "active",
) -> None:
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO control.environments "
                "(environment_id, user_id, deployment_type, postgres_cluster_id, "
                "database_name, region, credentials_secret_ref, status) VALUES "
                "(:id, :account, 'local', 'cluster', 'rosalind_env_test', NULL, "
                "'secret/env', :status)"
            ),
            {"id": environment_id, "account": account_id, "status": status},
        )
    engine.dispose()


@pytest.fixture()
def control_url() -> Iterator[str]:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _setup(url)
        yield url


def test_resolve_or_provision_is_idempotent(control_url: str) -> None:
    repository = ControlAccountRepository(control_database_url=control_url)

    first = repository.resolve_or_provision("issuer", "subject-1")
    second = repository.resolve_or_provision("issuer", "subject-1")

    assert first.account_id == second.account_id
    assert first.status is AccountStatus.ACTIVE


def test_mail_address_is_stored_once(control_url: str) -> None:
    repository = ControlAccountRepository(control_database_url=control_url)

    account = repository.resolve_or_provision(
        "issuer", "subject-1", mail_address="Alice@Rosalind.Test"
    )
    engine = create_engine(control_url)
    with engine.connect() as connection:
        stored = connection.execute(
            text(
                "SELECT mail_address FROM control.principals "
                "WHERE issuer = 'issuer' AND subject = 'subject-1'"
            )
        ).scalar_one()
    assert stored == "alice@rosalind.test"

    again = repository.resolve_or_provision(
        "issuer", "subject-1", mail_address="other@rosalind.test"
    )
    assert again.account_id == account.account_id
    with engine.connect() as connection:
        stored = connection.execute(
            text(
                "SELECT mail_address FROM control.principals "
                "WHERE issuer = 'issuer' AND subject = 'subject-1'"
            )
        ).scalar_one()
    assert stored == "alice@rosalind.test"
    engine.dispose()


def test_suspended_account_is_reported(control_url: str) -> None:
    repository = ControlAccountRepository(control_database_url=control_url)
    account = repository.resolve_or_provision("issuer", "subject-1")

    engine = create_engine(control_url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE control.accounts SET status = 'suspended' "
                "WHERE account_id = :id"
            ),
            {"id": account.account_id},
        )
    engine.dispose()

    fetched = repository.get("issuer", "subject-1")
    assert fetched is not None
    assert fetched.status is AccountStatus.SUSPENDED


def test_environment_ownership_and_status(control_url: str) -> None:
    accounts = ControlAccountRepository(control_database_url=control_url)
    account = accounts.resolve_or_provision("issuer", "subject-1")
    other = accounts.resolve_or_provision("issuer", "subject-2")
    environment_id = uuid.uuid4()
    _insert_environment(control_url, environment_id, account_id=account.account_id)

    environments = ControlEnvironmentRepository(control_database_url=control_url)
    resolved = environments.resolve_for_account(account.account_id)
    assert resolved.environment_id == environment_id
    assert resolved.database_locator == "rosalind_env_test"

    with pytest.raises(EnvironmentNotFoundError):
        environments.resolve_for_account(other.account_id)

    with pytest.raises(EnvironmentNotOwnedError):
        environments.resolve_for_account(
            other.account_id, requested_environment_id=environment_id
        )

    with pytest.raises(EnvironmentNotFoundError):
        environments.resolve_for_account(account.account_id, uuid.uuid4())


def test_service_credential_resolution(control_url: str) -> None:
    environment_id = uuid.uuid4()
    _insert_environment(control_url, environment_id, account_id=None)
    engine = create_engine(control_url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO control.environment_service_credentials "
                "(environment_id, service, role_name, secret_ref) VALUES "
                "(:id, 'indexing', 'r_env_indexing', 'env/x/indexing')"
            ),
            {"id": environment_id},
        )
    engine.dispose()

    environments = ControlEnvironmentRepository(control_database_url=control_url)
    credential = environments.resolve_service_credential(environment_id, "indexing")
    assert credential is not None
    assert credential.role_name == "r_env_indexing"
    assert credential.secret_ref == "env/x/indexing"
    assert environments.resolve_service_credential(environment_id, "source") is None


def test_source_credential_resolution(control_url: str) -> None:
    environment_id = uuid.uuid4()
    account_id = uuid.uuid4()
    _insert_environment(control_url, environment_id, account_id=account_id)
    engine = create_engine(control_url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO control.source_credentials "
                "(environment_id, account_id, mailbox_address, secret_ref, status) "
                "VALUES (:env, :account, 'alice@rosalind.test', "
                "'source/env/alice', 'active')"
            ),
            {"env": environment_id, "account": account_id},
        )
    engine.dispose()

    environments = ControlEnvironmentRepository(control_database_url=control_url)
    credential = environments.resolve_source_credential(environment_id, account_id)
    assert credential is not None
    assert credential.mailbox_address == "alice@rosalind.test"
    assert credential.secret_ref == "source/env/alice"
    assert environments.resolve_source_credential(environment_id, uuid.uuid4()) is None


def test_active_database_rechecks_status(control_url: str) -> None:
    environments = ControlEnvironmentRepository(control_database_url=control_url)
    active_id = uuid.uuid4()
    suspended_id = uuid.uuid4()
    _insert_environment(control_url, active_id, account_id=None)
    _insert_environment(control_url, suspended_id, account_id=None, status="suspended")

    assert environments.resolve_active_database(active_id) == "rosalind_env_test"
    with pytest.raises(EnvironmentNotActiveError):
        environments.resolve_active_database(suspended_id)
    with pytest.raises(EnvironmentNotFoundError):
        environments.resolve_active_database(uuid.uuid4())
