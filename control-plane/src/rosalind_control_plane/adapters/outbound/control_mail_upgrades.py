"""Read pending SMTP-edge upgrades from the control-plane registry."""

from __future__ import annotations

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from rosalind_control_plane.application.ports.mail_upgrades import (
    MailUpgradeCandidate,
)

__all__ = ["ControlMailUpgrades"]

_SELECT_PENDING = text(
    "SELECT DISTINCT ON (m.environment_id) "
    "m.environment_id, p.issuer, p.mail_address "
    "FROM control.mail_environments m "
    "JOIN control.principals p ON p.account_id = m.account_id "
    "WHERE m.status = 'ready' "
    "AND m.config_version < :min_version "
    "AND p.mail_address IS NOT NULL "
    "ORDER BY m.environment_id, p.created_at"
)


class ControlMailUpgrades:
    def __init__(self, control_database_url: str, engine: Engine | None = None) -> None:
        self._engine = engine or create_engine(control_database_url, pool_pre_ping=True)

    def list_pending(self, *, min_version: int) -> tuple[MailUpgradeCandidate, ...]:
        with self._engine.connect() as connection:
            rows = (
                connection.execute(_SELECT_PENDING, {"min_version": min_version})
                .mappings()
                .all()
            )
        return tuple(
            MailUpgradeCandidate(
                environment_id=row["environment_id"],
                issuer=str(row["issuer"]),
                mail_address=str(row["mail_address"]),
            )
            for row in rows
        )
