"""Per-user data environment resolution and provisioning ports.

Every persistent operation must first resolve the environment it targets. The
concrete adapter decides how environments are stored (a local registry today,
the control plane later) and how their databases and object prefixes are
created.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class DataEnvironment:
    """Connection and storage target for one user's personal data plane."""

    id: uuid.UUID
    name: str
    database_url: str
    object_prefix: str
    secret_namespace: str


class EnvironmentResolver(Protocol):
    def resolve(self, environment_id: uuid.UUID) -> DataEnvironment: ...


class EnvironmentProvisioner(Protocol):
    async def provision(self, *, name: str) -> DataEnvironment: ...

    async def deprovision(self, environment_id: uuid.UUID) -> None: ...
