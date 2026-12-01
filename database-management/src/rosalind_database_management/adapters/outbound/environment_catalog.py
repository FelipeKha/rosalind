"""Resolve migration environments from a directory of bundled service migrations.

The migrator image places each service's Alembic environment under
``<catalog_root>/<component_key>`` (for example ``/app/migrations/source``).
The service key is also the PostgreSQL schema that owns the migration history,
unless an override is supplied.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from rosalind_database_management.application.ports.migration_environment import (
    MigrationEnvironment,
)


class DirectoryEnvironmentCatalog:
    def __init__(
        self,
        root: Path,
        *,
        version_schemas: Mapping[str, str] | None = None,
    ) -> None:
        self._root = root
        self._schemas = dict(version_schemas or {})
        self._cache: dict[str, MigrationEnvironment] = {}

    def get(self, key: str) -> MigrationEnvironment:
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        location = self._root / key
        if not (location / "env.py").is_file():
            raise KeyError(key)
        environment = MigrationEnvironment(
            key=key,
            script_location=location,
            version_table_schema=self._schemas.get(key, key),
        )
        self._cache[key] = environment
        return environment

    def all(self) -> Mapping[str, MigrationEnvironment]:
        if not self._root.is_dir():
            return {}
        environments: dict[str, MigrationEnvironment] = {}
        for child in sorted(self._root.iterdir()):
            if child.is_dir() and (child / "env.py").is_file():
                environments[child.name] = self.get(child.name)
        return environments
