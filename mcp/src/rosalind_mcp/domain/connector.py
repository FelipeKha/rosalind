"""Pure connector values."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

__all__ = [
    "ConnectorContext",
    "ConnectorDenied",
    "ConnectorGrant",
    "InsufficientScope",
]


class ConnectorDenied(Exception):
    """The caller has no active connector grant for this connection."""


class InsufficientScope(Exception):
    """The connection has not granted a scope the tool requires."""

    def __init__(self, scope: str) -> None:
        super().__init__(f"missing scope {scope!r}")
        self.scope = scope


@dataclass(frozen=True, slots=True)
class ConnectorGrant:
    connection_id: uuid.UUID
    account_id: uuid.UUID
    oauth_client_id: str
    granted_scopes: frozenset[str]
    status: str


@dataclass(frozen=True, slots=True)
class ConnectorContext:
    account_id: uuid.UUID
    keycloak_subject: str
    connection_id: uuid.UUID
    oauth_client_id: str
    scopes: frozenset[str]
