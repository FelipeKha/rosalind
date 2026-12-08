from __future__ import annotations

import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from rosalind_control_plane.adapters.outbound.control_mail_environments import (
    ControlMailEnvironmentRegistry,
)
from rosalind_control_plane.adapters.outbound.control_mail_relay import (
    ControlMailRelayCredentials,
)
from rosalind_control_plane.adapters.outbound.control_mail_upgrades import (
    ControlMailUpgrades,
)
from rosalind_control_plane.adapters.outbound.file_secrets import FileSecretStore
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
    except OSError, subprocess.SubprocessError:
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


def _account_with_address(url: str, address: str) -> uuid.UUID:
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
                "(issuer, subject, account_id, mail_address, created_at) "
                "VALUES ('https://issuer.example', :subject, :id, :address, now())"
            ),
            {"subject": address, "id": account_id, "address": address},
        )
    engine.dispose()
    return account_id


def _routes(url: str, address: str) -> list[dict[str, object]]:
    engine = create_engine(url)
    with engine.connect() as connection:
        rows = (
            connection.execute(
                text(
                    "SELECT address, lmtp_host, lmtp_port, status "
                    "FROM mail_routing.mailbox_routes WHERE address = :address"
                ),
                {"address": address},
            )
            .mappings()
            .all()
        )
    engine.dispose()
    return [dict(row) for row in rows]


def test_mailbox_route_follows_environment_lifecycle() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_control_migrations(url)
        address = "alice@rosalind.test"
        account_id = _account_with_address(url, address)
        registry = ControlMailEnvironmentRegistry(url)

        environment = registry.create(
            account_id=account_id, provisioning_operation_id="op-1"
        )
        registry.update_details(
            environment.environment_id,
            ProvisioningDetails(lmtp_host="rosalind-mail-abc", lmtp_port=24),
        )
        registry.update_status(environment.environment_id, MailEnvironmentStatus.READY)

        rows = _routes(url, address)
        assert rows == [
            {
                "address": address,
                "lmtp_host": "rosalind-mail-abc",
                "lmtp_port": 24,
                "status": "active",
            }
        ]

        registry.update_status(
            environment.environment_id, MailEnvironmentStatus.SUSPENDED
        )
        assert _routes(url, address)[0]["status"] == "suspended"

        registry.update_status(
            environment.environment_id, MailEnvironmentStatus.DELETING
        )
        registry.update_status(
            environment.environment_id, MailEnvironmentStatus.DELETED
        )
        assert _routes(url, address) == []


def test_relay_credentials_store_verifier_and_revoke(tmp_path: Path) -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_control_migrations(url)
        account_id = _account_with_address(url, "bob@rosalind.test")
        registry = ControlMailEnvironmentRegistry(url)
        environment = registry.create(
            account_id=account_id, provisioning_operation_id="op-2"
        )

        store = ControlMailRelayCredentials(url, secrets=FileSecretStore(tmp_path))
        credentials = store.ensure(environment_id=environment.environment_id)
        assert credentials.username == f"relay-{environment.environment_id.hex}"
        assert credentials.password
        assert store.ensure(environment_id=environment.environment_id) == credentials

        engine = create_engine(url)
        with engine.connect() as connection:
            verifier = connection.execute(
                text(
                    "SELECT password_verifier FROM control.mail_relay_credentials "
                    "WHERE environment_id = :id"
                ),
                {"id": environment.environment_id},
            ).scalar_one()
        engine.dispose()
        assert verifier.startswith("{SSHA256}")
        assert credentials.password not in verifier

        store.revoke(environment_id=environment.environment_id)
        engine = create_engine(url)
        with engine.connect() as connection:
            status = connection.execute(
                text(
                    "SELECT status FROM control.mail_relay_credentials "
                    "WHERE environment_id = :id"
                ),
                {"id": environment.environment_id},
            ).scalar_one()
        engine.dispose()
        assert status == "revoked"


def test_pending_upgrades_only_include_ready_envs_without_lmtp() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_control_migrations(url)
        old_account = _account_with_address(url, "old@rosalind.test")
        new_account = _account_with_address(url, "new@rosalind.test")
        registry = ControlMailEnvironmentRegistry(url)

        old = registry.create(
            account_id=old_account, provisioning_operation_id="upgrade-old"
        )
        new = registry.create(
            account_id=new_account, provisioning_operation_id="upgrade-new"
        )
        registry.update_details(
            new.environment_id,
            ProvisioningDetails(
                lmtp_host="rosalind-mail-new", lmtp_port=24, config_version=2
            ),
        )
        registry.update_status(old.environment_id, MailEnvironmentStatus.READY)
        registry.update_status(new.environment_id, MailEnvironmentStatus.READY)

        pending = ControlMailUpgrades(url).list_pending(min_version=2)

        assert [candidate.environment_id for candidate in pending] == [
            old.environment_id
        ]
        assert pending[0].mail_address == "old@rosalind.test"
