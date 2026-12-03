from __future__ import annotations

import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from rosalind_control_plane.adapters.outbound.control_environments import (
    ControlEnvironmentResolver,
    EnvironmentNotFoundError,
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


def test_resolve_environment_from_registry() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_control_migrations(url)

        environment_id = uuid.uuid4()
        engine = create_engine(url)
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO control.environments ("
                    "environment_id, user_id, deployment_type, postgres_cluster_id, "
                    "database_name, region, credentials_secret_ref, status, "
                    "created_at, updated_at"
                    ") VALUES ("
                    ":id, NULL, 'local', 'cluster-a', :dbname, NULL, "
                    "'secret/env', 'active', now(), now())"
                ),
                {"id": environment_id, "dbname": postgres.dbname},
            )
        engine.dispose()

        resolver = ControlEnvironmentResolver(
            control_database_url=url, admin_database_url=url
        )
        resolved = resolver.resolve(environment_id)
        assert resolved.environment_id == environment_id
        assert resolved.database_name == postgres.dbname
        assert resolved.database_url.endswith(f"/{postgres.dbname}")

        with pytest.raises(EnvironmentNotFoundError):
            resolver.resolve(uuid.uuid4())
