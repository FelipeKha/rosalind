"""Ports for binding a Keycloak principal to a control-plane environment."""

from __future__ import annotations

import uuid
from typing import Protocol

__all__ = ["PrincipalRegistry"]


class PrincipalRegistry(Protocol):
    def resolve_or_create(self, issuer: str, subject: str) -> uuid.UUID:
        """Return the account for a Keycloak identity, creating it if needed."""

    def bind_environment(
        self, environment_id: uuid.UUID, account_id: uuid.UUID
    ) -> None:
        """Bind an environment to an account, rejecting conflicting rebinds."""

    def set_account_status(self, account_id: uuid.UUID, status: str) -> None:
        """Set a Rosalind account's lifecycle status."""
