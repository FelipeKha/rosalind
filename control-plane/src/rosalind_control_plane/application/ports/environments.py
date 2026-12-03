"""Port for resolving a target environment's database connection."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class ResolvedEnvironment:
    """A resolved target database for one user environment."""

    environment_id: uuid.UUID
    database_name: str
    database_url: str


class EnvironmentResolver(Protocol):
    def resolve(self, environment_id: uuid.UUID) -> ResolvedEnvironment: ...
