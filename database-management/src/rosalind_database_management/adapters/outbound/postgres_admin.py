"""Administrative PostgreSQL operations for provisioning.

``CREATE DATABASE`` cannot run inside a transaction, so the admin engine uses
AUTOCOMMIT. Identifiers are validated before quoting to avoid injection.
"""

from __future__ import annotations

import re

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url

_IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]*$")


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

    def _validate(self, name: str) -> None:
        if _IDENTIFIER.match(name) is None:
            raise ValueError(f"invalid identifier {name!r}")
