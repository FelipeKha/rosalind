from __future__ import annotations

import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from rosalind_source_integration.application.ports.environments import DataEnvironment
from rosalind_source_integration.orchestration.activities import source as activities
from rosalind_source_integration.orchestration.contracts import (
    EnsureSourceAccountInput,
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


def _migrate(url: str) -> None:
    engine = create_engine(url)
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    engine.dispose()


def test_ensure_source_account_is_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _migrate(url)
        environment_id = uuid.uuid4()
        account_id = uuid.uuid4()

        monkeypatch.setattr(activities, "_assert_owned", lambda *a, **k: None)
        monkeypatch.setattr(
            activities,
            "_resolve",
            lambda env_id: DataEnvironment(
                id=env_id,
                name="rosalind_env_test",
                database_url=url,
                object_prefix="envs/test",
                secret_namespace="rosalind/env/test",
            ),
        )

        request = EnsureSourceAccountInput(
            environment_id=environment_id, account_id=account_id
        )
        first = activities.ensure_source_account(request)
        second = activities.ensure_source_account(request)

        assert first.source_account_id == second.source_account_id

        engine = create_engine(url)
        with engine.connect() as connection:
            rows = (
                connection.execute(
                    text(
                        "SELECT id, provider_account_id, source_type "
                        "FROM source.source_accounts"
                    )
                )
                .mappings()
                .all()
            )
        engine.dispose()
        assert len(rows) == 1
        assert str(rows[0]["id"]) == str(first.source_account_id)
        assert rows[0]["provider_account_id"] == str(account_id)
        assert rows[0]["source_type"] == "stalwart_jmap"
