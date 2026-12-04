from __future__ import annotations

import shutil
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from rosalind_control_plane.adapters.outbound.control_mail_environments import (
    ControlMailEnvironmentRegistry,
)
from rosalind_control_plane.application.ports.mail_environments import (
    ProvisioningDetails,
)
from rosalind_control_plane.domain.mail import MailEnvironmentStatus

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


def _account(url: str, subject: str) -> uuid.UUID:
    account_id = uuid.uuid4()
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO control.accounts "
                "(account_id, status, created_at, updated_at) "
                "VALUES (:id, 'active', now(), now())"
            ),
            {"id": account_id},
        )
        connection.execute(
            text(
                "INSERT INTO control.principals "
                "(issuer, subject, account_id, created_at) "
                "VALUES ('https://issuer.example', :subject, :id, now())"
            ),
            {"subject": subject, "id": account_id},
        )
    engine.dispose()
    return account_id


def test_create_is_idempotent_per_operation_id() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_control_migrations(url)
        account_id = _account(url, "subject-1")
        registry = ControlMailEnvironmentRegistry(url)

        first = registry.create(account_id=account_id, provisioning_operation_id="op-1")
        second = registry.create(
            account_id=account_id, provisioning_operation_id="op-1"
        )

        assert first.environment_id == second.environment_id
        assert first.status is MailEnvironmentStatus.REQUESTED


def test_one_live_environment_per_account() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_control_migrations(url)
        account_id = _account(url, "subject-2")
        registry = ControlMailEnvironmentRegistry(url)

        registry.create(account_id=account_id, provisioning_operation_id="op-1")

        with pytest.raises(ValueError):
            registry.create(account_id=account_id, provisioning_operation_id="op-2")


def test_delete_releases_the_live_slot() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_control_migrations(url)
        account_id = _account(url, "subject-3")
        registry = ControlMailEnvironmentRegistry(url)

        first = registry.create(account_id=account_id, provisioning_operation_id="op-1")
        registry.update_status(first.environment_id, MailEnvironmentStatus.DELETING)
        registry.update_status(first.environment_id, MailEnvironmentStatus.DELETED)
        assert registry.find_live_for_account(account_id) is None

        second = registry.create(
            account_id=account_id, provisioning_operation_id="op-2"
        )
        assert second.environment_id != first.environment_id


def test_list_ready_returns_only_ready_environments() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_control_migrations(url)
        ready_account = _account(url, "subject-ready")
        requested_account = _account(url, "subject-requested")
        registry = ControlMailEnvironmentRegistry(url)

        ready = registry.create(
            account_id=ready_account, provisioning_operation_id="op-ready"
        )
        registry.update_status(ready.environment_id, MailEnvironmentStatus.PROVISIONING)
        registry.update_status(ready.environment_id, MailEnvironmentStatus.READY)
        registry.create(
            account_id=requested_account, provisioning_operation_id="op-requested"
        )

        environments = registry.list_ready()

        assert [environment.environment_id for environment in environments] == [
            ready.environment_id
        ]


def test_details_readiness_and_status_round_trip() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_control_migrations(url)
        account_id = _account(url, "subject-4")
        registry = ControlMailEnvironmentRegistry(url)
        environment = registry.create(
            account_id=account_id, provisioning_operation_id="op-1"
        )

        registry.update_details(
            environment.environment_id,
            ProvisioningDetails(
                runtime_ref="rosalind-mail-env",
                private_endpoint="http://rosalind-mail-env:8080",
                volume_ref="rosalind-mail-env-data",
                postgres_cluster_id="mail-cluster",
                database_name="stalwart_env",
                database_secret_ref="secret/mail/db",
                s3_bucket="stalwart-env",
                s3_secret_ref="secret/mail/s3",
                object_prefix="env/",
                config_ref="config/mail/env",
            ),
        )
        registry.update_status(
            environment.environment_id, MailEnvironmentStatus.PROVISIONING
        )
        registry.update_status(environment.environment_id, MailEnvironmentStatus.READY)
        now = datetime.now(UTC)
        registry.record_readiness(environment.environment_id, ok=True, at=now)

        loaded = registry.get(environment.environment_id)
        assert loaded.status is MailEnvironmentStatus.READY
        assert loaded.is_routable is True
        assert loaded.runtime_ref == "rosalind-mail-env"
        assert loaded.database_name == "stalwart_env"
        assert loaded.s3_bucket == "stalwart-env"
        assert loaded.last_readiness_ok is True
        assert loaded.last_readiness_at is not None
