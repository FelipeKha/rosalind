from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        result = subprocess.run(
            ["docker", "info"],
            capture_output=True,
            timeout=10,
            check=False,
        )
    except OSError:
        return False
    except subprocess.SubprocessError:
        return False
    return result.returncode == 0


pytestmark = pytest.mark.skipif(
    not _docker_available(), reason="Docker daemon is not available"
)


def test_control_migration_creates_schema_and_tables() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        engine = create_engine(url)
        config = Config(str(PROJECT_ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
        config.set_main_option("sqlalchemy.url", url)

        with engine.connect() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")

        tables = set(inspect(engine).get_table_names(schema="control"))
        assert {
            "environments",
            "migration_releases",
            "database_migration_runs",
            "mail_environments",
            "alembic_version",
        } <= tables
        principal_columns = {
            column["name"]
            for column in inspect(engine).get_columns("principals", schema="control")
        }
        assert "mail_address" in principal_columns
        engine.dispose()
