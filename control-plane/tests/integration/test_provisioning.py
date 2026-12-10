from __future__ import annotations

import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError, ProgrammingError

from rosalind_control_plane.adapters.outbound.control_environments import (
    ControlEnvironmentResolver,
)
from rosalind_control_plane.adapters.outbound.control_registry import (
    ControlEnvironmentRegistry,
)
from rosalind_control_plane.adapters.outbound.environment_catalog import (
    DirectoryEnvironmentCatalog,
)
from rosalind_control_plane.adapters.outbound.environment_migration import (
    EnvironmentMigrationExecutor,
)
from rosalind_control_plane.adapters.outbound.executor_applier import (
    ExecutorMigrationApplier,
)
from rosalind_control_plane.adapters.outbound.file_secrets import FileSecretStore
from rosalind_control_plane.adapters.outbound.postgres_admin import (
    PostgresDatabaseAdmin,
)
from rosalind_control_plane.adapters.outbound.service_credentials import (
    ServiceRoleCredentialProvisioner,
)
from rosalind_control_plane.application.ports.provisioning import (
    MigrationApplier,
)
from rosalind_control_plane.application.services.provisioning import (
    ProvisioningError,
    ProvisioningService,
)
from rosalind_control_plane.domain.manifest import ManifestComponent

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
    for schema in ("source", "content", "indexing"):
        op.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
        op.create_table(
            "widgets",
            sa.Column("id", sa.Integer(), primary_key=True),
            schema=schema,
        )


def downgrade() -> None:
    for schema in ("source", "content", "indexing"):
        op.drop_table("widgets", schema=schema)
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


def _write_source_environment(root: Path) -> None:
    env_dir = root / "source"
    (env_dir / "versions").mkdir(parents=True)
    (env_dir / "env.py").write_text(_ENV_PY, encoding="utf-8")
    (env_dir / "versions" / "0001_init.py").write_text(_VERSION_PY, encoding="utf-8")


def _service(
    url: str,
    applier: MigrationApplier,
    *,
    service_roles: ServiceRoleCredentialProvisioner | None = None,
) -> ProvisioningService:
    return ProvisioningService(
        database_admin=PostgresDatabaseAdmin(url),
        registry=ControlEnvironmentRegistry(url),
        applier=applier,
        database_prefix="rosalind_env_",
        deployment_type="local",
        postgres_cluster_id="cluster-a",
        region=None,
        credentials_secret_ref="secret/env",
        service_roles=service_roles,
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


def _role_url(base_url: str, role: str, password: str, database: str) -> str:
    return (
        make_url(base_url)
        .set(username=role, password=password, database=database)
        .render_as_string(hide_password=False)
    )


def test_provision_creates_least_privilege_service_roles(tmp_path: Path) -> None:
    from testcontainers.community.postgres import PostgresContainer

    root = tmp_path / "migrations"
    _write_source_environment(root)
    catalog = DirectoryEnvironmentCatalog(root)
    secret_root = tmp_path / "secrets"

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_control_migrations(url)
        admin = PostgresDatabaseAdmin(url)
        registry = ControlEnvironmentRegistry(url)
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
        secrets = FileSecretStore(secret_root)
        provisioner = ServiceRoleCredentialProvisioner(
            database_admin=admin, registry=registry, secrets=secrets
        )
        service = _service(url, applier, service_roles=provisioner)

        environment_id = service.provision(name="rolesprov")
        database_name = "rosalind_env_rolesprov"

        engine = create_engine(url)
        with engine.connect() as connection:
            rows = (
                connection.execute(
                    text(
                        "SELECT service, role_name, secret_ref "
                        "FROM control.environment_service_credentials "
                        "WHERE environment_id = :environment_id"
                    ),
                    {"environment_id": environment_id},
                )
                .mappings()
                .all()
            )
        engine.dispose()
        credentials = {
            row["service"]: (row["role_name"], row["secret_ref"]) for row in rows
        }
        assert set(credentials) == {
            "source_integration",
            "content_processing",
            "indexing",
            "retrieval",
            "reconciliation",
        }

        source_role, source_ref = credentials["source_integration"]
        source_url = _role_url(url, source_role, secrets.get(source_ref), database_name)
        engine = create_engine(source_url)
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO source.widgets (id) VALUES (1)"))
        engine.dispose()

        content_role, content_ref = credentials["content_processing"]
        content_url = _role_url(
            url, content_role, secrets.get(content_ref), database_name
        )
        engine = create_engine(content_url)
        with engine.connect() as connection:
            assert (
                connection.execute(text("SELECT count(*) FROM source.widgets")).scalar()
                == 1
            )
        with pytest.raises(ProgrammingError):
            with engine.begin() as connection:
                connection.execute(text("INSERT INTO source.widgets (id) VALUES (2)"))
        engine.dispose()

        index_role, index_ref = credentials["indexing"]
        assert secrets.get(index_ref) != secrets.get(source_ref)
        index_url = _role_url(url, index_role, secrets.get(index_ref), database_name)
        engine = create_engine(index_url)
        with engine.connect() as connection:
            assert (
                connection.execute(text("SELECT count(*) FROM source.widgets")).scalar()
                == 1
            )
        with pytest.raises(ProgrammingError):
            with engine.begin() as connection:
                connection.execute(text("INSERT INTO source.widgets (id) VALUES (3)"))
        engine.dispose()

        retrieval_role, retrieval_ref = credentials["retrieval"]
        assert secrets.get(retrieval_ref) not in {
            secrets.get(source_ref),
            secrets.get(index_ref),
        }
        retrieval_url = _role_url(
            url, retrieval_role, secrets.get(retrieval_ref), database_name
        )
        engine = create_engine(retrieval_url)
        with engine.connect() as connection:
            assert (
                connection.execute(text("SELECT count(*) FROM source.widgets")).scalar()
                == 1
            )
            assert (
                connection.execute(
                    text("SELECT count(*) FROM content.widgets")
                ).scalar()
                == 0
            )
            assert (
                connection.execute(
                    text("SELECT count(*) FROM indexing.widgets")
                ).scalar()
                == 0
            )
        for statement in (
            "INSERT INTO source.widgets (id) VALUES (4)",
            "UPDATE source.widgets SET id = 10",
            "DELETE FROM source.widgets",
            "CREATE TABLE source.forbidden (id int)",
        ):
            with pytest.raises(ProgrammingError):
                with engine.begin() as connection:
                    connection.execute(text(statement))
        engine.dispose()

        # A retrieval role is bound to its own database; PUBLIC CONNECT is
        # revoked and no grant exists for another tenant's database.
        admin.create_database("rosalind_env_other")
        admin.configure_database_connect(database_name="rosalind_env_other", roles=())
        other_url = _role_url(
            url, retrieval_role, secrets.get(retrieval_ref), "rosalind_env_other"
        )
        other_engine = create_engine(other_url)
        with pytest.raises(OperationalError):
            with other_engine.connect():
                pass
        other_engine.dispose()
