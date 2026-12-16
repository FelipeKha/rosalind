"""Read-only ingestion progress summary for the user's environment."""

from __future__ import annotations

from rosalind_retrieval.application.ports import (
    EnvironmentResolver,
    IngestionCounts,
    IngestionStatusReader,
    PrincipalResolver,
    VerifiedToken,
)

__all__ = ["IngestionStatusService"]


class IngestionStatusService:
    def __init__(
        self,
        *,
        principal_resolver: PrincipalResolver,
        environment_resolver: EnvironmentResolver,
        reader: IngestionStatusReader,
    ) -> None:
        self._principals = principal_resolver
        self._environments = environment_resolver
        self._reader = reader

    def status(self, token: VerifiedToken) -> IngestionCounts:
        account_id = self._principals.resolve(token.issuer, token.subject)
        environment = self._environments.resolve(account_id)
        return self._reader.counts(environment)
