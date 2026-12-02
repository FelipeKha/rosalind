"""Resolve a validated Keycloak principal to a Rosalind account.

This is not an authentication store: Keycloak validates the token. The control
plane only maps ``(issuer, subject)`` to a local product account, and accounts to
their data environment. Raw SQL is used so the retrieval service keeps no import
dependency on the database-management service.
"""

from __future__ import annotations

import uuid

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

__all__ = ["ControlPrincipalResolver"]

_DEV_ISSUER = "local"

_SELECT_PRINCIPAL = text(
    "SELECT account_id FROM control.principals "
    "WHERE issuer = :issuer AND subject = :subject"
)
_INSERT_ACCOUNT = text(
    "INSERT INTO control.accounts (account_id, created_at) VALUES (:account_id, now())"
)
_INSERT_PRINCIPAL = text(
    "INSERT INTO control.principals (issuer, subject, account_id, created_at) "
    "VALUES (:issuer, :subject, :account_id, now())"
)


class ControlPrincipalResolver:
    def __init__(
        self,
        *,
        control_database_url: str,
        dev_account_id: uuid.UUID | None = None,
        engine: Engine | None = None,
    ) -> None:
        self._engine = engine or create_engine(control_database_url, pool_pre_ping=True)
        self._dev_account_id = dev_account_id

    def resolve(self, issuer: str, subject: str) -> uuid.UUID:
        if issuer == _DEV_ISSUER and self._dev_account_id is not None:
            return self._dev_account_id

        existing = self._lookup(issuer, subject)
        if existing is not None:
            return existing

        account_id = uuid.uuid4()
        try:
            with self._engine.begin() as connection:
                connection.execute(_INSERT_ACCOUNT, {"account_id": account_id})
                connection.execute(
                    _INSERT_PRINCIPAL,
                    {
                        "issuer": issuer,
                        "subject": subject,
                        "account_id": account_id,
                    },
                )
        except IntegrityError:
            raced = self._lookup(issuer, subject)
            if raced is None:
                raise
            return raced
        return account_id

    def _lookup(self, issuer: str, subject: str) -> uuid.UUID | None:
        with self._engine.connect() as connection:
            row = connection.execute(
                _SELECT_PRINCIPAL, {"issuer": issuer, "subject": subject}
            ).first()
        return None if row is None else row[0]
