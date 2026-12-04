from __future__ import annotations

import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from rosalind_control_plane.adapters.outbound.control_signups import (
    ControlSignupRepository,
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


def _seed(url: str, *, address: str, with_environment: bool) -> uuid.UUID:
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
                "VALUES (:issuer, :subject, :account_id, :address, now())"
            ),
            {
                "issuer": "https://issuer.example",
                "subject": str(account_id),
                "account_id": account_id,
                "address": address,
            },
        )
        if with_environment:
            connection.execute(
                text(
                    "INSERT INTO control.mail_environments "
                    "(environment_id, account_id, status, created_at, updated_at) "
                    "VALUES (:id, :account_id, 'ready', now(), now())"
                ),
                {"id": uuid.uuid4(), "account_id": account_id},
            )
    engine.dispose()
    return account_id


def test_lists_only_active_accounts_without_a_live_environment() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_control_migrations(url)
        pending = _seed(url, address="alice@rosalind.test", with_environment=False)
        _seed(url, address="bob@rosalind.test", with_environment=True)

        candidates = ControlSignupRepository(url).list_unprovisioned()

        assert [candidate.account_id for candidate in candidates] == [pending]
        assert candidates[0].mail_address == "alice@rosalind.test"
        assert candidates[0].issuer == "https://issuer.example"
