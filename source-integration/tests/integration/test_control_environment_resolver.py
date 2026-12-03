from __future__ import annotations

import shutil
import subprocess
import uuid

import pytest
from sqlalchemy import create_engine, text

from rosalind_source_integration.adapters.outbound.environments import (
    ControlEnvironmentResolver,
    EnvironmentNotActiveError,
    EnvironmentNotFoundError,
)

_CONTROL_DDL = """
CREATE SCHEMA IF NOT EXISTS control;
CREATE TABLE control.environments (
    environment_id UUID PRIMARY KEY,
    user_id UUID,
    deployment_type TEXT NOT NULL DEFAULT 'local',
    database_name TEXT NOT NULL,
    credentials_secret_ref TEXT NOT NULL DEFAULT 'rosalind/env/test',
    status TEXT NOT NULL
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


def _insert(url: str, environment_id: uuid.UUID, status: str) -> None:
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text(_CONTROL_DDL))
        connection.execute(
            text(
                "INSERT INTO control.environments "
                "(environment_id, database_name, status) "
                "VALUES (:id, 'rosalind_env_test', :status)"
            ),
            {"id": environment_id, "status": status},
        )
    engine.dispose()


def test_resolve_active_environment() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        environment_id = uuid.uuid4()
        _insert(url, environment_id, "active")

        resolver = ControlEnvironmentResolver(
            control_database_url=url, admin_database_url=url
        )
        environment = resolver.resolve(environment_id)
        assert environment.id == environment_id
        assert environment.name == "rosalind_env_test"
        assert environment.database_url.endswith("/rosalind_env_test")
        assert environment.object_prefix == f"envs/{environment_id}"
        assert environment.secret_namespace == f"rosalind/env/{environment_id}"


def test_resolve_rejects_inactive_and_missing() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        environment_id = uuid.uuid4()
        _insert(url, environment_id, "suspended")
        resolver = ControlEnvironmentResolver(
            control_database_url=url, admin_database_url=url
        )
        with pytest.raises(EnvironmentNotActiveError):
            resolver.resolve(environment_id)
        with pytest.raises(EnvironmentNotFoundError):
            resolver.resolve(uuid.uuid4())
