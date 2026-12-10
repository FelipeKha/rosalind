"""Control-registry adapter for connector grants.

Owners can list and revoke their own grants. Activation is performed by the MCP
workload through its own narrow adapter; this module is the control-plane side.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from rosalind_control_plane.adapters.outbound.persistence.models import (
    ConnectorGrant as ConnectorGrantRow,
)
from rosalind_control_plane.application.ports.connectors import ConnectorGrant

__all__ = ["ControlConnectorGrantRegistry"]


class ControlConnectorGrantRegistry:
    def __init__(self, control_database_url: str, engine: Engine | None = None) -> None:
        self._engine = engine or create_engine(control_database_url, pool_pre_ping=True)

    def list_for_account(self, account_id: uuid.UUID) -> tuple[ConnectorGrant, ...]:
        with Session(self._engine) as session:
            rows = session.execute(
                select(ConnectorGrantRow)
                .where(ConnectorGrantRow.account_id == account_id)
                .order_by(ConnectorGrantRow.created_at.desc())
            ).scalars()
            return tuple(_grant(row) for row in rows)

    def get(self, connection_id: uuid.UUID) -> ConnectorGrant | None:
        with Session(self._engine) as session:
            row = session.get(ConnectorGrantRow, connection_id)
            return None if row is None else _grant(row)

    def revoke(
        self, connection_id: uuid.UUID, account_id: uuid.UUID, reason: str
    ) -> bool:
        with Session(self._engine) as session:
            row = session.get(ConnectorGrantRow, connection_id)
            if row is None or row.account_id != account_id:
                return False
            if row.status == "revoked":
                return False
            row.status = "revoked"
            row.revoked_at = datetime.now(UTC)
            row.revocation_reason = reason
            session.commit()
            return True


def _grant(row: ConnectorGrantRow) -> ConnectorGrant:
    return ConnectorGrant(
        connection_id=row.connection_id,
        account_id=row.account_id,
        oauth_client_id=row.oauth_client_id,
        client_display_name=row.client_display_name,
        granted_scopes=frozenset(row.granted_scopes or ()),
        status=row.status,
        created_at=row.created_at,
        last_used_at=row.last_used_at,
        revoked_at=row.revoked_at,
        revocation_reason=row.revocation_reason,
    )
