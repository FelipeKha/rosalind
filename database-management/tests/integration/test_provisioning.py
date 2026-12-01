from __future__ import annotations

import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from rosalind_database_management.adapters.outbound.control_environments import (
    ControlEnvironmentResolver,
)
from rosalind_database_management.adapters.outbound.control_registry import (
    ControlEnvironmentRegistry,
)
from rosalind_database_management.adapters.outbound.environment_catalog import (
    DirectoryEnvironmentCatalog,
)
from rosalind_database_management.adapters.outbound.environment_migration import (
    EnvironmentMigrationExecutor,
)
from rosalind_database_management.adapters.outbound.executor_applier import (
    ExecutorMigrationApplier,
)
from rosalind_database_management.adapters.outbound.postgres_admin import (
    PostgresDatabaseAdmin,
)
from rosalind_database_management.application.ports.provisioning import (
    MigrationApplier,
)
from rosalind_database_management.application.services.provisioning import (
    ProvisioningError,
    ProvisioningService,
)
from rosalind_database_management.domain.manifest import ManifestComponent

PROJECT_ROOT = Path(__file__).resolve().parents[2]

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


class FailingApplier:
    def apply(self, environment_id: uuid.UUID) -> None:
        raise RuntimeError("boom")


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


def _write_source_environment(root: Path) -> None:
    env_dir = root / "source"
    (env_dir / "versions").mkdir(parents=True)
    (env_dir / "env.py").write_text(_ENV_PY, encoding="utf-8")
    (env_dir / "versions" / "0001_init.py").write_text(_VERSION_PY, encoding="utf-8")


def _service(url: str, applier: MigrationApplier) -> ProvisioningService:
    return ProvisioningService(
        database_admin=PostgresDatabaseAdmin(url),
        registry=ControlEnvironmentRegistry(url),
        applier=applier,
        database_prefix="rosalind_env_",
        deployment_type="local",
        postgres_cluster_id="cluster-a",
        region=None,
        credentials_secret_ref="secret/env",
    )


def test_provision_creates_migrates_and_activates(tmp_path: Path) -> None:
    from testcontainers.community.postgres import PostgresContainer

    root = tmp_path / "migrations"
    _write_source_environment(root)
    catalog = DirectoryEnvironmentCatalog(root)

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_control_migrations(url)

        resolver = ControlEnvironmentResolver(
            control_database_url=url, admin_database_url=url
        )
        executor = EnvironmentMigrationExecutor(
            resolver=resolver, catalog=catalog, lock_timeout_seconds=5
        )
        applier = ExecutorMigrationApplier(
            executor=executor,
            release_id="0.1.0",
            components=[
                ManifestComponent(
                    name="source",
                    migration_environment="source",
                    target_revision="0001",
                    depends_on=(),
                )
            ],
        )
        service = _service(url, applier)

        environment_id = service.provision(name="testprov")
        assert ControlEnvironmentRegistry(url).get_status(environment_id) == "active"

        resolved = resolver.resolve(environment_id)
        assert resolved.database_name == "rosalind_env_testprov"
        engine = create_engine(resolved.database_url)
        tables = set(inspect(engine).get_table_names(schema="source"))
        assert {"widgets", "alembic_version"} <= tables
        engine.dispose()


def test_provision_failure_marks_unavailable(tmp_path: Path) -> None:
    from testcontainers.community.postgres import PostgresContainer

    root = tmp_path / "migrations"
    _write_source_environment(root)

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_control_migrations(url)
        service = _service(url, FailingApplier())

        with pytest.raises(ProvisioningError):
            service.provision(name="failprov")

        engine = create_engine(url)
        with engine.connect() as connection:
            status = connection.execute(
                text(
                    "SELECT status FROM control.environments "
                    "WHERE database_name = :name"
                ),
                {"name": "rosalind_env_failprov"},
            ).scalar_one()
        engine.dispose()
        assert status == "unavailable"
