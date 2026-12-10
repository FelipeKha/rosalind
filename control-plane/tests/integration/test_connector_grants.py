from __future__ import annotations

import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from rosalind_control_plane.adapters.outbound.control_connectors import (
    ControlConnectorGrantRegistry,
)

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


def _apply_migrations(url: str) -> None:
    engine = create_engine(url)
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    engine.dispose()


def _seed(url: str, account_id: uuid.UUID, connection_id: uuid.UUID) -> None:
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO control.accounts (account_id, status, created_at, "
                "updated_at) VALUES (:account, 'active', now(), now())"
            ),
            {"account": account_id},
        )
        connection.execute(
            text(
                "INSERT INTO control.connector_grants "
                "(connection_id, account_id, keycloak_subject, oauth_client_id, "
                " granted_scopes, status, created_at) VALUES "
                "(:connection, :account, 'subject-1', 'rosalind-mcp', "
                " '[\"email:search\", \"email:read\"]'::jsonb, 'active', now())"
            ),
            {"connection": connection_id, "account": account_id},
        )
    engine.dispose()


def test_list_and_revoke_connector_grants() -> None:
    from testcontainers.community.postgres import PostgresContainer

    account_id = uuid.uuid4()
    other_account = uuid.uuid4()
    connection_id = uuid.uuid4()
    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_migrations(url)
        _seed(url, account_id, connection_id)
        registry = ControlConnectorGrantRegistry(url)

        grants = registry.list_for_account(account_id)
        assert [grant.connection_id for grant in grants] == [connection_id]
        assert grants[0].granted_scopes == frozenset({"email:search", "email:read"})
        assert grants[0].status == "active"

        assert registry.revoke(connection_id, other_account, "user_disconnect") is False
        assert registry.revoke(connection_id, account_id, "user_disconnect") is True
        assert registry.revoke(connection_id, account_id, "user_disconnect") is False

        revoked = registry.get(connection_id)
        assert revoked is not None
        assert revoked.status == "revoked"
        assert revoked.revocation_reason == "user_disconnect"
