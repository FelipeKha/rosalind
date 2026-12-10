"""Administrative PostgreSQL operations for provisioning.

``CREATE DATABASE`` cannot run inside a transaction, so the admin engine uses
AUTOCOMMIT. Identifiers are validated before quoting to avoid injection.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url

_IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]*$")
_ALLOWED_PRIVILEGES = frozenset(
    {"SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"}
)
_WRITE_PRIVILEGES = frozenset({"INSERT", "UPDATE", "DELETE", "TRUNCATE"})


def _is_writable(privileges: Sequence[str]) -> bool:
    return bool(_WRITE_PRIVILEGES.intersection(privileges))


class PostgresDatabaseAdmin:
    def __init__(self, admin_database_url: str, engine: Engine | None = None) -> None:
        self._admin_url = make_url(admin_database_url)
        self._engine = engine or create_engine(
            admin_database_url, isolation_level="AUTOCOMMIT"
        )

    def database_exists(self, name: str) -> bool:
        self._validate(name)
        with self._engine.connect() as connection:
            result = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": name},
            ).scalar()
        return result is not None

    def create_database(self, name: str) -> None:
        self._validate(name)
        with self._engine.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}"'))

    def ensure_extension(self, name: str, extension: str) -> None:
        self._validate(name)
        self._validate(extension)
        database_url = self._admin_url.set(database=name)
        engine = create_engine(database_url, isolation_level="AUTOCOMMIT")
        try:
            with engine.connect() as connection:
                connection.execute(
                    text(f'CREATE EXTENSION IF NOT EXISTS "{extension}"')
                )
        finally:
            engine.dispose()

    def create_login_role(self, name: str, password: str) -> None:
        """Create (or rotate) a cluster-wide login role with a password."""
        self._validate(name)
        if not password:
            raise ValueError("role password must not be empty")
        literal = "'" + password.replace("'", "''") + "'"
        with self._engine.connect() as connection:
            exists = connection.execute(
                text("SELECT 1 FROM pg_roles WHERE rolname = :name"),
                {"name": name},
            ).scalar()
            if exists is None:
                connection.execute(
                    text(f'CREATE ROLE "{name}" LOGIN PASSWORD {literal}')
                )
            else:
                connection.execute(
                    text(f'ALTER ROLE "{name}" WITH LOGIN PASSWORD {literal}')
                )

    def grant_service_role(
        self,
        *,
        name: str,
        database_name: str,
        grants: Mapping[str, Sequence[str]],
    ) -> None:
        """Grant per-schema table/sequence privileges to a login role.

        ``grants`` maps a schema name to the table privileges the role needs.
        Sequence usage is always granted for writable schemas, and default
        privileges are set so future tables are covered.
        """
        self._validate(name)
        self._validate(database_name)
        for schema, privileges in grants.items():
            self._validate(schema)
            for privilege in privileges:
                if privilege not in _ALLOWED_PRIVILEGES:
                    raise ValueError(f"invalid privilege {privilege!r}")
        database_url = self._admin_url.set(database=database_name)
        engine = create_engine(database_url, isolation_level="AUTOCOMMIT")
        try:
            with engine.connect() as connection:
                connection.execute(
                    text(f'GRANT CONNECT ON DATABASE "{database_name}" TO "{name}"')
                )
                for schema, privileges in grants.items():
                    connection.execute(
                        text(f'GRANT USAGE ON SCHEMA "{schema}" TO "{name}"')
                    )
                    if privileges:
                        grant = ", ".join(privileges)
                        connection.execute(
                            text(
                                f"GRANT {grant} ON ALL TABLES IN SCHEMA "
                                f'"{schema}" TO "{name}"'
                            )
                        )
                        connection.execute(
                            text(
                                f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{schema}" '
                                f'GRANT {grant} ON TABLES TO "{name}"'
                            )
                        )
                    if _is_writable(privileges):
                        connection.execute(
                            text(
                                f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA "
                                f'"{schema}" TO "{name}"'
                            )
                        )
                        connection.execute(
                            text(
                                f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{schema}" '
                                f'GRANT USAGE, SELECT ON SEQUENCES TO "{name}"'
                            )
                        )
        finally:
            engine.dispose()

    def configure_database_connect(
        self, *, database_name: str, roles: Sequence[str]
    ) -> None:
        """Restrict CONNECT on a database to the supplied roles.

        PostgreSQL grants CONNECT to ``PUBLIC`` by default, so a cluster-wide
        login role could otherwise reach every tenant database. Revoke the
        public grant and re-grant CONNECT to exactly the roles provisioned for
        this environment.
        """
        self._validate(database_name)
        for role in roles:
            self._validate(role)
        database_url = self._admin_url.set(database=database_name)
        engine = create_engine(database_url, isolation_level="AUTOCOMMIT")
        try:
            with engine.connect() as connection:
                connection.execute(
                    text(f'REVOKE CONNECT ON DATABASE "{database_name}" FROM PUBLIC')
                )
                for role in roles:
                    connection.execute(
                        text(f'GRANT CONNECT ON DATABASE "{database_name}" TO "{role}"')
                    )
        finally:
            engine.dispose()

    def drop_login_role(self, name: str) -> None:
        self._validate(name)
        with self._engine.connect() as connection:
            connection.execute(text(f'DROP ROLE IF EXISTS "{name}"'))

    def _validate(self, name: str) -> None:
        if _IDENTIFIER.match(name) is None:
            raise ValueError(f"invalid identifier {name!r}")
