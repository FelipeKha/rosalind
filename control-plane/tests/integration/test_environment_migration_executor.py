from __future__ import annotations

import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect

from rosalind_control_plane.adapters.outbound.environment_catalog import (
    DirectoryEnvironmentCatalog,
)
from rosalind_control_plane.adapters.outbound.environment_migration import (
    EnvironmentMigrationExecutor,
)
from rosalind_control_plane.application.ports.environments import (
    ResolvedEnvironment,
)
from rosalind_control_plane.domain.manifest import ManifestComponent

_ENV_PY = """
from __future__ import annotations

from alembic import context

config = context.config
connection = config.attributes["connection"]
context.configure(
    connection=connection,
    target_metadata=None,
    version_table="alembic_version",
    version_table_schema="{schema}",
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
        "{table}",
        sa.Column("id", sa.Integer(), primary_key=True),
        schema="{schema}",
    )


def downgrade() -> None:
    op.drop_table("{table}", schema="{schema}")
"""


class FakeResolver:
    def __init__(self, database_url: str) -> None:
        self._database_url = database_url

    def resolve(self, environment_id: uuid.UUID) -> ResolvedEnvironment:
        return ResolvedEnvironment(
            environment_id=environment_id,
            database_name="rosalind_env_test",
            database_url=self._database_url,
        )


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


def _write_environment(root: Path, key: str, schema: str, table: str) -> None:
    env_dir = root / key
    (env_dir / "versions").mkdir(parents=True)
    (env_dir / "env.py").write_text(_ENV_PY.format(schema=schema), encoding="utf-8")
    (env_dir / "versions" / "0001_init.py").write_text(
        _VERSION_PY.format(schema=schema, table=table), encoding="utf-8"
    )


def test_executor_migrates_in_dependency_order(tmp_path: Path) -> None:
    from testcontainers.community.postgres import PostgresContainer

    root = tmp_path / "migrations"
    _write_environment(root, "source", "source", "widgets")
    _write_environment(root, "content", "content", "gadgets")
    catalog = DirectoryEnvironmentCatalog(root)

    source_component = ManifestComponent(
        name="source",
        migration_environment="source",
        target_revision="0001",
        depends_on=(),
    )
    content_component = ManifestComponent(
        name="content",
        migration_environment="content",
        target_revision="0001",
        depends_on=("source",),
    )

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        executor = EnvironmentMigrationExecutor(
            resolver=FakeResolver(url), catalog=catalog, lock_timeout_seconds=5
        )
        environment_id = uuid.uuid4()

        # Pass components deliberately out of order; the executor orders them.
        first = executor.migrate(
            release_id="0.1.0",
            environment_id=environment_id,
            components=[content_component, source_component],
        )
        assert first.status == "succeeded"
        assert [item.name for item in first.components] == ["source", "content"]
        assert all(item.previous_revision is None for item in first.components)

        second = executor.migrate(
            release_id="0.1.0",
            environment_id=environment_id,
            components=[source_component, content_component],
        )
        assert second.status == "succeeded"
        assert all(item.previous_revision == "0001" for item in second.components), (
            second.components
        )

        engine = create_engine(url)
        inspector = inspect(engine)
        assert "widgets" in inspector.get_table_names(schema="source")
        assert "gadgets" in inspector.get_table_names(schema="content")
        engine.dispose()


def test_executor_reports_unknown_revision_as_failed(tmp_path: Path) -> None:
    from testcontainers.community.postgres import PostgresContainer

    root = tmp_path / "migrations"
    _write_environment(root, "source", "source", "widgets")
    catalog = DirectoryEnvironmentCatalog(root)

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        executor = EnvironmentMigrationExecutor(
            resolver=FakeResolver(postgres.get_connection_url()),
            catalog=catalog,
            lock_timeout_seconds=5,
        )
        outcome = executor.migrate(
            release_id="0.1.0",
            environment_id=uuid.uuid4(),
            components=[
                ManifestComponent(
                    name="source",
                    migration_environment="source",
                    target_revision="9999",
                    depends_on=(),
                )
            ],
        )
        assert outcome.status == "failed"
        assert outcome.error_code == "ManifestError"
