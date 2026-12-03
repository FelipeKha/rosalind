from __future__ import annotations

import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from rosalind_control_plane.adapters.outbound.control_principals import (
    ControlPrincipalRegistry,
)
from rosalind_control_plane.application.services.account_lifecycle import (
    AccountLifecycleService,
)
from rosalind_control_plane.application.services.principal_binding import (
    PrincipalBindingError,
    PrincipalBindingService,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]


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


def _apply_control_migrations(url: str) -> None:
    engine = create_engine(url)
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    engine.dispose()


def _insert_environment(url: str, environment_id: uuid.UUID) -> None:
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO control.environments "
                "(environment_id, user_id, deployment_type, postgres_cluster_id, "
                "database_name, region, credentials_secret_ref, status, "
                "created_at, updated_at) VALUES "
                "(:id, NULL, 'local', 'cluster-a', 'rosalind_env_bound', NULL, "
                "'secret/env', 'active', now(), now())"
            ),
            {"id": environment_id},
        )
    engine.dispose()


def _bound_user(url: str, environment_id: uuid.UUID) -> uuid.UUID | None:
    engine = create_engine(url)
    with engine.connect() as connection:
        value = connection.execute(
            text("SELECT user_id FROM control.environments WHERE environment_id = :id"),
            {"id": environment_id},
        ).scalar_one()
    engine.dispose()
    return value


def test_bind_principal_creates_account_and_is_idempotent() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_control_migrations(url)
        environment_id = uuid.uuid4()
        _insert_environment(url, environment_id)

        service = PrincipalBindingService(ControlPrincipalRegistry(url))
        account_id = service.bind(
            environment_id=environment_id,
            issuer="https://issuer.example/realms/rosalind",
            subject="subject-1",
        )
        assert _bound_user(url, environment_id) == account_id

        again = service.bind(
            environment_id=environment_id,
            issuer="https://issuer.example/realms/rosalind",
            subject="subject-1",
        )
        assert again == account_id

        with pytest.raises(PrincipalBindingError):
            service.bind(
                environment_id=environment_id,
                issuer="https://issuer.example/realms/rosalind",
                subject="subject-2",
            )


def test_account_lifecycle_status_is_persisted() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_control_migrations(url)
        environment_id = uuid.uuid4()
        _insert_environment(url, environment_id)

        registry = ControlPrincipalRegistry(url)
        account_id = PrincipalBindingService(registry).bind(
            environment_id=environment_id, issuer="issuer", subject="subject"
        )

        lifecycle = AccountLifecycleService(registry)
        assert lifecycle.suspend(account_id) == "suspended"

        engine = create_engine(url)
        with engine.connect() as connection:
            status = connection.execute(
                text("SELECT status FROM control.accounts WHERE account_id = :id"),
                {"id": account_id},
            ).scalar_one()
        engine.dispose()
        assert status == "suspended"

        assert lifecycle.activate(account_id) == "active"


def test_bind_principal_rejects_unknown_environment() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_control_migrations(url)
        service = PrincipalBindingService(ControlPrincipalRegistry(url))

        with pytest.raises(PrincipalBindingError):
            service.bind(
                environment_id=uuid.uuid4(),
                issuer="issuer",
                subject="subject",
            )
