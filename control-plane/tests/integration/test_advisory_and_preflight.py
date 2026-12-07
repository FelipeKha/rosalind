from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from rosalind_control_plane.adapters.outbound.advisory_lock import (
    AdvisoryLock,
    acquire_migration_lock,
    migration_lock_key,
)
from rosalind_control_plane.adapters.outbound.alembic_runner import AlembicRunner
from rosalind_control_plane.adapters.outbound.environment_catalog import (
    DirectoryEnvironmentCatalog,
)
from rosalind_control_plane.adapters.outbound.schema_preflight import (
    SchemaValidationError,
    ensure_service_schema,
    verify_revision,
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


def test_advisory_lock_excludes_concurrent_holders() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        engine = create_engine(postgres.get_connection_url())
        key = migration_lock_key("rosalind_env_a")

        with engine.connect() as first, engine.connect() as second:
            lock_first = AdvisoryLock(first, key)
            lock_second = AdvisoryLock(second, key)
            assert lock_first.try_acquire() is True
            assert lock_second.try_acquire() is False
            lock_first.release()
            assert lock_second.try_acquire() is True
            lock_second.release()
        engine.dispose()


def test_lock_released_when_session_ends() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        engine = create_engine(postgres.get_connection_url())
        key = migration_lock_key("rosalind_env_b")

        first = engine.connect()
        assert AdvisoryLock(first, key).try_acquire() is True
        first.close()
        engine.dispose()

        engine = create_engine(postgres.get_connection_url())
        with engine.connect() as second:
            assert AdvisoryLock(second, key).try_acquire() is True
            AdvisoryLock(second, key).release()
        engine.dispose()


def test_preflight_schema_and_revision_validation(tmp_path: Path) -> None:
    from testcontainers.community.postgres import PostgresContainer

    root = tmp_path / "migrations"
    _write_environment(root)
    environment = DirectoryEnvironmentCatalog(root).get("source")

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        engine = create_engine(postgres.get_connection_url())
        with engine.connect() as connection:
            ensure_service_schema(connection, environment.version_table_schema)
            connection.commit()

            with acquire_migration_lock(
                connection, database_name="rosalind_env_c", timeout_seconds=5
            ):
                AlembicRunner(environment).upgrade(connection, "0001")

            verify_revision(connection, environment, "0001")
            with pytest.raises(SchemaValidationError):
                verify_revision(connection, environment, "0002")
        engine.dispose()
