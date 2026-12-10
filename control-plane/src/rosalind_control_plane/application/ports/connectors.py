"""Port for reading and revoking connector grants."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

__all__ = ["ConnectorGrant", "ConnectorGrantRegistry"]


@dataclass(frozen=True, slots=True)
class ConnectorGrant:
    connection_id: uuid.UUID
    account_id: uuid.UUID
    oauth_client_id: str
    client_display_name: str | None
    granted_scopes: frozenset[str]
    status: str
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None
    revocation_reason: str | None


class ConnectorGrantRegistry(Protocol):
    def list_for_account(self, account_id: uuid.UUID) -> tuple[ConnectorGrant, ...]: ...

    def get(self, connection_id: uuid.UUID) -> ConnectorGrant | None: ...

    def revoke(
        self, connection_id: uuid.UUID, account_id: uuid.UUID, reason: str
    ) -> bool:
        """Revoke a grant owned by the account; return whether a row changed."""
