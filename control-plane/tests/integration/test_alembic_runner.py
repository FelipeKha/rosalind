from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

from rosalind_control_plane.adapters.outbound.alembic_runner import AlembicRunner
from rosalind_control_plane.adapters.outbound.environment_catalog import (
    DirectoryEnvironmentCatalog,
)

_ENV_PY = """
from __future__ import annotations

from alembic import context

config = context.config
connection = config.attributes["connection"]
context.configure(
    connection=connection,
    target_metadata=None,
    version_table="alembic_version",
    version_table_schema="source",
    include_schemas=True,
)
with context.begin_transaction():
    context.run_migrations()
"""

_VERSION_PY = """
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "widgets",
        sa.Column("id", sa.Integer(), primary_key=True),
        schema="source",
    )


def downgrade() -> None:
    op.drop_table("widgets", schema="source")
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


def _write_environment(root: Path) -> None:
    env_dir = root / "source"
    (env_dir / "versions").mkdir(parents=True)
    (env_dir / "env.py").write_text(_ENV_PY, encoding="utf-8")
    (env_dir / "versions" / "0001_init.py").write_text(_VERSION_PY, encoding="utf-8")


def test_runner_upgrades_with_supplied_connection(tmp_path: Path) -> None:
    from testcontainers.community.postgres import PostgresContainer

    root = tmp_path / "migrations"
    _write_environment(root)

    catalog = DirectoryEnvironmentCatalog(root)
    runner = AlembicRunner(catalog.get("source"))

    assert runner.has_revision("0001")
    assert not runner.has_revision("9999")

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        engine = create_engine(postgres.get_connection_url())
        with engine.connect() as connection:
            connection.execute(text('CREATE SCHEMA IF NOT EXISTS "source"'))
            connection.commit()
            runner.upgrade(connection, "0001")
            assert runner.current_heads(connection) == ("0001",)

        tables = set(inspect(engine).get_table_names(schema="source"))
        assert "widgets" in tables
        engine.dispose()
