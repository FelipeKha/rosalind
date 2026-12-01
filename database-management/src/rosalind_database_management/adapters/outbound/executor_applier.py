"""Migration applier that runs the executor synchronously.

Provisioning uses the same migration definitions as upgrades. This adapter wraps
``EnvironmentMigrationExecutor`` and converts a failed outcome into an exception
so provisioning can mark the environment unavailable. In production the same
port can be satisfied by a Temporal starter that awaits the release workflow.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from rosalind_database_management.adapters.outbound.environment_migration import (
    EnvironmentMigrationExecutor,
)
from rosalind_database_management.domain.manifest import ManifestComponent


class ExecutorMigrationApplier:
    def __init__(
        self,
        *,
        executor: EnvironmentMigrationExecutor,
        release_id: str,
        components: Sequence[ManifestComponent],
    ) -> None:
        self._executor = executor
        self._release_id = release_id
        self._components = tuple(components)

    def apply(self, environment_id: uuid.UUID) -> None:
        outcome = self._executor.migrate(
            release_id=self._release_id,
            environment_id=environment_id,
            components=self._components,
        )
        if outcome.status != "succeeded":
            raise RuntimeError(
                outcome.error_message or f"migration failed: {outcome.status}"
            )
