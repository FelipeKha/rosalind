from __future__ import annotations

import shutil
import subprocess
import uuid

import pytest
from sqlalchemy import create_engine, text

from rosalind_identity import (
    MailEnvironmentNotFoundError,
    MailEnvironmentNotReadyError,
)
from rosalind_identity.adapters.outbound.control_postgres import (
    ControlMailEnvironmentRepository,
)

_CONTROL_DDL = """
CREATE SCHEMA control;
CREATE TABLE control.accounts (
    account_id UUID PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE control.mail_environments (
    environment_id UUID PRIMARY KEY,
    account_id UUID NOT NULL REFERENCES control.accounts(account_id),
    status TEXT NOT NULL,
    private_endpoint TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        result = subprocess.run(
            ["docker", "info"], capture_output=True, timeout=10, check=False
        )
    except OSError:
        return False
    except subprocess.SubprocessError:
        return False
    return result.returncode == 0


pytestmark = pytest.mark.skipif(
    not _docker_available(), reason="Docker daemon is not available"
)


def _setup(url: str) -> None:
    engine = create_engine(url)
    with engine.begin() as connection:
        for statement in _CONTROL_DDL.split(";"):
            if statement.strip():
                connection.execute(text(statement))
    engine.dispose()


def _account(url: str) -> uuid.UUID:
    account_id = uuid.uuid4()
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO control.accounts (account_id) VALUES (:id)"),
            {"id": account_id},
        )
    engine.dispose()
    return account_id


def _environment(
    url: str,
    *,
    account_id: uuid.UUID,
    status: str,
    endpoint: str | None,
) -> uuid.UUID:
    environment_id = uuid.uuid4()
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO control.mail_environments "
                "(environment_id, account_id, status, private_endpoint) "
                "VALUES (:id, :account, :status, :endpoint)"
            ),
            {
                "id": environment_id,
                "account": account_id,
                "status": status,
                "endpoint": endpoint,
            },
        )
    engine.dispose()
    return environment_id


def test_ready_environment_resolves() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _setup(url)
        account_id = _account(url)
        environment_id = _environment(
            url,
            account_id=account_id,
            status="ready",
            endpoint="http://rosalind-mail-env:8080",
        )

        resolved = ControlMailEnvironmentRepository(
            control_database_url=url
        ).resolve_ready(account_id)

        assert resolved.environment_id == environment_id
        assert resolved.private_endpoint == "http://rosalind-mail-env:8080"
        assert resolved.status == "ready"


@pytest.mark.parametrize("status", ["requested", "provisioning", "suspended", "failed"])
def test_non_ready_environment_fails_closed(status: str) -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _setup(url)
        account_id = _account(url)
        _environment(
            url,
            account_id=account_id,
            status=status,
            endpoint="http://rosalind-mail-env:8080",
        )

        with pytest.raises(MailEnvironmentNotReadyError):
            ControlMailEnvironmentRepository(control_database_url=url).resolve_ready(
                account_id
            )


def test_missing_environment_raises_not_found() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _setup(url)
        account_id = _account(url)

        with pytest.raises(MailEnvironmentNotFoundError):
            ControlMailEnvironmentRepository(control_database_url=url).resolve_ready(
                account_id
            )


def test_deleted_environment_is_ignored() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _setup(url)
        account_id = _account(url)
        _environment(
            url,
            account_id=account_id,
            status="deleted",
            endpoint="http://rosalind-mail-env:8080",
        )

        with pytest.raises(MailEnvironmentNotFoundError):
            ControlMailEnvironmentRepository(control_database_url=url).resolve_ready(
                account_id
            )
