"""PostgreSQL + S3 persistence provisioner for mail environments.

Each environment gets a dedicated PostgreSQL role and database on the shared
mail cluster, plus a dedicated S3 bucket. Credentials are generated once and
stored through the secret-store port; the registry only ever sees references.
"""

from __future__ import annotations

import json
import re
import uuid
from secrets import token_urlsafe

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from rosalind_control_plane.application.ports.mail_persistence import (
    BucketAdmin,
    MailPersistence,
)
from rosalind_control_plane.application.ports.secrets import SecretStore

__all__ = ["PostgresS3MailPersistenceProvisioner"]

_IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]*$")


class PostgresS3MailPersistenceProvisioner:
    def __init__(
        self,
        *,
        admin_database_url: str,
        postgres_cluster_id: str,
        s3: BucketAdmin,
        secrets: SecretStore,
        s3_access_key: str,
        s3_secret_key: str,
        database_prefix: str = "mail_env_",
        bucket_prefix: str = "stalwart-",
        engine: Engine | None = None,
    ) -> None:
        self._engine = engine or create_engine(
            admin_database_url, isolation_level="AUTOCOMMIT"
        )
        self._postgres_cluster_id = postgres_cluster_id
        self._s3 = s3
        self._secrets = secrets
        self._s3_access_key = s3_access_key
        self._s3_secret_key = s3_secret_key
        self._database_prefix = database_prefix
        self._bucket_prefix = bucket_prefix

    def provision(self, *, environment_id: uuid.UUID) -> MailPersistence:
        database_name = self._database_name(environment_id)
        role_name = database_name
        bucket = self._bucket_name(environment_id)
        database_secret_ref = f"mail/{environment_id}/db"
        s3_secret_ref = f"mail/{environment_id}/s3"

        password = self._password(database_secret_ref)
        self._ensure_role(role_name, password)
        self._ensure_database(database_name, role_name)

        self._secrets.put(
            s3_secret_ref,
            json.dumps(
                {
                    "access_key_id": self._s3_access_key,
                    "secret_access_key": self._s3_secret_key,
                }
            ),
        )
        self._s3.ensure_bucket(bucket)

        return MailPersistence(
            postgres_cluster_id=self._postgres_cluster_id,
            database_name=database_name,
            database_secret_ref=database_secret_ref,
            s3_bucket=bucket,
            s3_secret_ref=s3_secret_ref,
            object_prefix=f"mail/{environment_id}/",
        )

    def deprovision(
        self, *, environment_id: uuid.UUID, persistence: MailPersistence
    ) -> None:
        self._s3.delete_bucket(persistence.s3_bucket)
        database_name = persistence.database_name
        role_name = database_name
        with self._engine.connect() as connection:
            connection.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :name AND pid <> pg_backend_pid()"
                ),
                {"name": database_name},
            )
            connection.execute(text(f'DROP DATABASE IF EXISTS "{database_name}"'))
            connection.execute(text(f'DROP ROLE IF EXISTS "{role_name}"'))
        self._secrets.delete(persistence.database_secret_ref)
        self._secrets.delete(persistence.s3_secret_ref)

    def _database_name(self, environment_id: uuid.UUID) -> str:
        name = f"{self._database_prefix}{environment_id.hex}"
        self._validate(name)
        return name

    def _bucket_name(self, environment_id: uuid.UUID) -> str:
        name = f"{self._bucket_prefix}{environment_id.hex}"
        if not re.match(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$", name):
            raise ValueError(f"invalid bucket name {name!r}")
        return name

    def _password(self, reference: str) -> str:
        try:
            return self._secrets.get(reference)
        except KeyError:
            password = token_urlsafe(32)
            self._secrets.put(reference, password)
            return password

    def _ensure_role(self, name: str, password: str) -> None:
        self._validate(name)
        literal = password.replace("'", "''")
        with self._engine.connect() as connection:
            exists = connection.execute(
                text("SELECT 1 FROM pg_roles WHERE rolname = :name"),
                {"name": name},
            ).scalar()
            if exists:
                connection.execute(
                    text(f"ALTER ROLE \"{name}\" WITH LOGIN PASSWORD '{literal}'")
                )
            else:
                connection.execute(
                    text(f"CREATE ROLE \"{name}\" WITH LOGIN PASSWORD '{literal}'")
                )

    def _ensure_database(self, name: str, owner: str) -> None:
        self._validate(name)
        self._validate(owner)
        with self._engine.connect() as connection:
            exists = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": name},
            ).scalar()
            if exists:
                connection.execute(text(f'ALTER DATABASE "{name}" OWNER TO "{owner}"'))
            else:
                connection.execute(text(f'CREATE DATABASE "{name}" OWNER "{owner}"'))
            connection.execute(
                text(f'GRANT ALL PRIVILEGES ON DATABASE "{name}" TO "{owner}"')
            )

    @staticmethod
    def _validate(name: str) -> None:
        if _IDENTIFIER.match(name) is None:
            raise ValueError(f"invalid identifier {name!r}")
