"""Find signed-up accounts that have no live mail environment yet."""

from __future__ import annotations

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from rosalind_control_plane.application.ports.signups import SignupCandidate

__all__ = ["ControlSignupRepository"]

_SELECT_UNPROVISIONED = text(
    "SELECT DISTINCT ON (a.account_id) "
    "a.account_id, p.issuer, p.mail_address "
    "FROM control.accounts a "
    "JOIN control.principals p ON p.account_id = a.account_id "
    "WHERE a.status = 'active' "
    "AND p.mail_address IS NOT NULL "
    "AND NOT EXISTS ("
    "  SELECT 1 FROM control.mail_environments m "
    "  WHERE m.account_id = a.account_id AND m.status <> 'deleted'"
    ") "
    "ORDER BY a.account_id, p.created_at"
)


class ControlSignupRepository:
    def __init__(self, control_database_url: str, engine: Engine | None = None) -> None:
        self._engine = engine or create_engine(control_database_url, pool_pre_ping=True)

    def list_unprovisioned(self) -> tuple[SignupCandidate, ...]:
        with self._engine.connect() as connection:
            rows = connection.execute(_SELECT_UNPROVISIONED).mappings().all()
        return tuple(
            SignupCandidate(
                account_id=row["account_id"],
                issuer=str(row["issuer"]),
                mail_address=str(row["mail_address"]),
            )
            for row in rows
        )
