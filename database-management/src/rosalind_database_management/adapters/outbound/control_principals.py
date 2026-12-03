"""Control-plane principal registry and environment binding."""

from __future__ import annotations

import uuid

from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from rosalind_database_management.adapters.outbound.persistence.models import (
    Account,
    Environment,
    Principal,
)

__all__ = ["ControlPrincipalRegistry"]


class ControlPrincipalRegistry:
    def __init__(self, control_database_url: str, engine: Engine | None = None) -> None:
        self._engine = engine or create_engine(control_database_url, pool_pre_ping=True)

    def resolve_or_create(self, issuer: str, subject: str) -> uuid.UUID:
        existing = self._lookup(issuer, subject)
        if existing is not None:
            return existing

        account_id = uuid.uuid4()
        with Session(self._engine) as session:
            session.add(Account(account_id=account_id))
            session.add(
                Principal(issuer=issuer, subject=subject, account_id=account_id)
            )
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                raced = self._lookup(issuer, subject)
                if raced is None:
                    raise
                return raced
        return account_id

    def bind_environment(
        self, environment_id: uuid.UUID, account_id: uuid.UUID
    ) -> None:
        with Session(self._engine) as session:
            environment = session.get(Environment, environment_id)
            if environment is None:
                raise LookupError(f"environment {environment_id} not found")
            if environment.user_id is not None and environment.user_id != account_id:
                raise ValueError(
                    f"environment {environment_id} is already bound to another account"
                )
            environment.user_id = account_id
            session.commit()

    def set_account_status(self, account_id: uuid.UUID, status: str) -> None:
        with Session(self._engine) as session:
            account = session.get(Account, account_id)
            if account is None:
                raise LookupError(f"account {account_id} not found")
            account.status = status
            session.commit()

    def _lookup(self, issuer: str, subject: str) -> uuid.UUID | None:
        with Session(self._engine) as session:
            return session.scalars(
                select(Principal.account_id).where(
                    Principal.issuer == issuer,
                    Principal.subject == subject,
                )
            ).first()
