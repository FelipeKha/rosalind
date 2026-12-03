from __future__ import annotations

import uuid

import pytest

from rosalind_database_management.application.services.account_lifecycle import (
    AccountLifecycleError,
    AccountLifecycleService,
)


class FakeRegistry:
    def __init__(self, *, known: bool = True) -> None:
        self._known = known
        self.status: str | None = None

    def resolve_or_create(self, issuer: str, subject: str) -> uuid.UUID:
        return uuid.uuid4()

    def bind_environment(
        self, environment_id: uuid.UUID, account_id: uuid.UUID
    ) -> None:
        pass

    def set_account_status(self, account_id: uuid.UUID, status: str) -> None:
        if not self._known:
            raise LookupError(str(account_id))
        self.status = status


def test_suspend_and_activate() -> None:
    registry = FakeRegistry()
    service = AccountLifecycleService(registry)
    account_id = uuid.uuid4()

    assert service.suspend(account_id) == "suspended"
    assert registry.status == "suspended"
    assert service.activate(account_id) == "active"
    assert registry.status == "active"


def test_unknown_status_is_rejected() -> None:
    service = AccountLifecycleService(FakeRegistry())
    with pytest.raises(AccountLifecycleError):
        service.set_status(uuid.uuid4(), "banished")


def test_unknown_account_is_rejected() -> None:
    service = AccountLifecycleService(FakeRegistry(known=False))
    with pytest.raises(AccountLifecycleError):
        service.suspend(uuid.uuid4())
