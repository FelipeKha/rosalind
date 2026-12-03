from __future__ import annotations

import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, make_url, text

from rosalind_control_plane.adapters.outbound.file_secrets import FileSecretStore
from rosalind_control_plane.adapters.outbound.mail_persistence import (
    PostgresS3MailPersistenceProvisioner,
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


class FakeBucketAdmin:
    def __init__(self) -> None:
        self.ensured: list[str] = []
        self.deleted: list[str] = []

    def ensure_bucket(self, name: str) -> None:
        if name not in self.ensured:
            self.ensured.append(name)

    def delete_bucket(self, name: str) -> None:
        self.deleted.append(name)


def _provisioner(
    url: str, buckets: FakeBucketAdmin, secrets: FileSecretStore
) -> PostgresS3MailPersistenceProvisioner:
    return PostgresS3MailPersistenceProvisioner(
        admin_database_url=url,
        postgres_cluster_id="mail-cluster",
        s3=buckets,
        secrets=secrets,
        s3_access_key="access",
        s3_secret_key="secret",
    )


def test_provision_creates_isolated_database_role_and_bucket(
    tmp_path: Path,
) -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        buckets = FakeBucketAdmin()
        secrets = FileSecretStore(tmp_path)
        provisioner = _provisioner(url, buckets, secrets)
        environment_id = uuid.uuid4()

        persistence = provisioner.provision(environment_id=environment_id)

        assert persistence.database_name == f"mail_env_{environment_id.hex}"
        assert persistence.s3_bucket == f"stalwart-{environment_id.hex}"
        assert persistence.object_prefix == f"mail/{environment_id}/"
        assert buckets.ensured == [persistence.s3_bucket]

        password = secrets.get(persistence.database_secret_ref)
        role_url = make_url(url).set(
            username=persistence.database_name,
            password=password,
            database=persistence.database_name,
        )
        role_engine = create_engine(role_url)
        with role_engine.connect() as connection:
            current = connection.execute(text("SELECT current_database()")).scalar()
        role_engine.dispose()
        assert current == persistence.database_name


def test_provision_is_idempotent_and_deprovision_cleans_up(
    tmp_path: Path,
) -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        buckets = FakeBucketAdmin()
        secrets = FileSecretStore(tmp_path)
        provisioner = _provisioner(url, buckets, secrets)
        environment_id = uuid.uuid4()

        first = provisioner.provision(environment_id=environment_id)
        password = secrets.get(first.database_secret_ref)
        second = provisioner.provision(environment_id=environment_id)

        assert second == first
        assert secrets.get(first.database_secret_ref) == password
        assert buckets.ensured == [first.s3_bucket]

        provisioner.deprovision(environment_id=environment_id, persistence=first)

        assert buckets.deleted == [first.s3_bucket]
        with pytest.raises(KeyError):
            secrets.get(first.database_secret_ref)
        with pytest.raises(KeyError):
            secrets.get(first.s3_secret_ref)

        admin = create_engine(url)
        with admin.connect() as connection:
            database = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": first.database_name},
            ).scalar()
            role = connection.execute(
                text("SELECT 1 FROM pg_roles WHERE rolname = :name"),
                {"name": first.database_name},
            ).scalar()
        admin.dispose()
        assert database is None
        assert role is None
