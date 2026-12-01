"""Per-user environment resolution port."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class DataEnvironment:
    id: uuid.UUID
    name: str
    database_url: str
    object_prefix: str
    secret_namespace: str


class EnvironmentResolver(Protocol):
    def resolve(self, environment_id: uuid.UUID) -> DataEnvironment: ...
