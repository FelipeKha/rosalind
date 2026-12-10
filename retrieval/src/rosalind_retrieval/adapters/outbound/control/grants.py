"""Second-layer connector-grant check at the internal retrieval boundary.

MCP already checks the grant on every request; re-checking here means a caller
that can mint a valid internal assertion still cannot use a revoked connection.
"""

from __future__ import annotations

import uuid

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

__all__ = ["ControlConnectorGrantChecker"]

_IS_ACTIVE = text(
    "SELECT 1 FROM control.connector_grants "
    "WHERE connection_id = :connection_id AND account_id = :account_id "
    "AND status = 'active'"
)


class ControlConnectorGrantChecker:
    def __init__(self, control_database_url: str, engine: Engine | None = None) -> None:
        self._engine = engine or create_engine(control_database_url, pool_pre_ping=True)

    def is_active(self, connection_id: uuid.UUID, account_id: uuid.UUID) -> bool:
        with self._engine.connect() as connection:
            row = connection.execute(
                _IS_ACTIVE,
                {"connection_id": connection_id, "account_id": account_id},
            ).first()
        return row is not None
