"""Ports for resolving service migration environments and revisions.

The application layer works with logical component keys (``source``,
``content``, ``indexing``) and never hard-codes filesystem paths or Alembic
types. Concrete adapters map a key to a migration environment and answer
revision-existence questions.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True, slots=True)
class MigrationEnvironment:
    """Where a service's Alembic migrations live and their version schema."""

    key: str
    script_location: Path
    version_table_schema: str


class EnvironmentCatalog(Protocol):
    def get(self, key: str) -> MigrationEnvironment: ...

    def all(self) -> Mapping[str, MigrationEnvironment]: ...


class RevisionCatalog(Protocol):
    def has_revision(self, environment_key: str, revision: str) -> bool: ...
