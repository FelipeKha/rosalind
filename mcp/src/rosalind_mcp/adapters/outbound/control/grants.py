"""Connector-grant store backed by the control registry.

MCP activates a grant on the first successful request for a connection and
never reactivates a revoked grant. Only identifiers, scopes and lifecycle state
are stored; tokens and secrets never reach this table.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from rosalind_mcp.domain.connector import ConnectorGrant

__all__ = ["ControlConnectorGrantStore"]

_ACTIVATE = text(
    "INSERT INTO control.connector_grants "
    "(connection_id, account_id, keycloak_subject, oauth_client_id, "
    " granted_scopes, status, created_at, last_used_at) "
    "VALUES (:connection_id, :account_id, :keycloak_subject, :oauth_client_id, "
    " CAST(:granted_scopes AS jsonb), 'active', now(), now()) "
    "ON CONFLICT (connection_id) DO UPDATE SET "
    " last_used_at = now(), "
    " granted_scopes = EXCLUDED.granted_scopes, "
    " keycloak_subject = EXCLUDED.keycloak_subject, "
    " oauth_client_id = EXCLUDED.oauth_client_id, "
    " status = CASE "
    "  WHEN control.connector_grants.status = 'revoked' THEN 'revoked' "
    "  ELSE 'active' END "
    "RETURNING connection_id, account_id, oauth_client_id, granted_scopes, status"
)
_SELECT_ACTIVE = text(
    "SELECT connection_id, account_id, oauth_client_id, granted_scopes, status "
    "FROM control.connector_grants "
    "WHERE connection_id = :connection_id AND account_id = :account_id "
    "AND status = 'active'"
)


class ControlConnectorGrantStore:
    def __init__(self, control_database_url: str, engine: Engine | None = None) -> None:
        self._engine = engine or create_engine(control_database_url, pool_pre_ping=True)

    def activate(
        self,
        *,
        connection_id: uuid.UUID,
        account_id: uuid.UUID,
        keycloak_subject: str,
        oauth_client_id: str,
        scopes: frozenset[str],
    ) -> ConnectorGrant:
        with self._engine.begin() as connection:
            row = (
                connection.execute(
                    _ACTIVATE,
                    {
                        "connection_id": connection_id,
                        "account_id": account_id,
                        "keycloak_subject": keycloak_subject,
                        "oauth_client_id": oauth_client_id,
                        "granted_scopes": json.dumps(sorted(scopes)),
                    },
                )
                .mappings()
                .one()
            )
        return _grant(row)

    def get_active(
        self, connection_id: uuid.UUID, account_id: uuid.UUID
    ) -> ConnectorGrant | None:
        with self._engine.connect() as connection:
            row = (
                connection.execute(
                    _SELECT_ACTIVE,
                    {"connection_id": connection_id, "account_id": account_id},
                )
                .mappings()
                .first()
            )
        return None if row is None else _grant(row)


def _grant(row: Any) -> ConnectorGrant:
    data = dict(row)
    scopes = data.get("granted_scopes") or []
    if isinstance(scopes, str):
        scopes = json.loads(scopes)
    return ConnectorGrant(
        connection_id=uuid.UUID(str(data["connection_id"])),
        account_id=uuid.UUID(str(data["account_id"])),
        oauth_client_id=str(data["oauth_client_id"]),
        granted_scopes=frozenset(str(scope) for scope in scopes),
        status=str(data["status"]),
    )
