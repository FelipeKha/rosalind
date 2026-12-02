"""Suspend, reactivate or mark a Rosalind account deleted.

Keycloak authenticates the human, but the Rosalind account has its own lifecycle
state so an already-issued access token stops working once the account is
suspended. Deleting the account is a separate data-retention workflow; this
service only changes the enforcement state.
"""

from __future__ import annotations

import uuid

from rosalind_database_management.application.ports.principals import (
    PrincipalRegistry,
)

__all__ = ["AccountLifecycleError", "AccountLifecycleService", "AccountState"]

_VALID = frozenset({"active", "suspended", "deleted"})


class AccountState:
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DELETED = "deleted"


class AccountLifecycleError(ValueError):
    """The requested account transition is invalid."""


class AccountLifecycleService:
    def __init__(self, registry: PrincipalRegistry) -> None:
        self._registry = registry

    def set_status(self, account_id: uuid.UUID, status: str) -> str:
        if status not in _VALID:
            raise AccountLifecycleError(f"unknown account status {status!r}")
        try:
            self._registry.set_account_status(account_id, status)
        except LookupError as exc:
            raise AccountLifecycleError(f"account {account_id} does not exist") from exc
        return status

    def suspend(self, account_id: uuid.UUID) -> str:
        return self.set_status(account_id, AccountState.SUSPENDED)

    def activate(self, account_id: uuid.UUID) -> str:
        return self.set_status(account_id, AccountState.ACTIVE)
