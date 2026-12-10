from __future__ import annotations

import uuid

import pytest
from rosalind_identity import (
    Account,
    AccountStatus,
    MailEnvironmentNotReadyError,
    ResolvedMailEnvironment,
)

from rosalind_jmap_gateway.source_routing import (
    ControlSourceRouteResolver,
    SourceAuthError,
)


class FakeAccounts:
    def __init__(self, account: Account | None) -> None:
        self.account = account

    def resolve_by_mail_address(self, mail_address: str) -> Account | None:
        return self.account


class FakeMailEnvironments:
    def __init__(self, environment_id: uuid.UUID) -> None:
        self.environment_id = environment_id

    def resolve_ready(self, account_id: uuid.UUID) -> ResolvedMailEnvironment:
        if account_id != ACCOUNT_ID:
            raise MailEnvironmentNotReadyError("wrong account")
        return ResolvedMailEnvironment(
            environment_id=self.environment_id,
            private_endpoint="http://private:8080",
            status="ready",
        )


ACCOUNT_ID = uuid.uuid4()


def _resolver(account: Account | None) -> ControlSourceRouteResolver:
    return ControlSourceRouteResolver(
        accounts=FakeAccounts(account),
        mail_environments=FakeMailEnvironments(uuid.uuid4()),
    )


def test_app_password_routes_to_mailbox_environment() -> None:
    route = _resolver(Account(account_id=ACCOUNT_ID)).resolve(
        "alice@rosalind.test", "app_secret"
    )
    assert route.account_id == ACCOUNT_ID
    assert route.endpoint == "http://private:8080"


def test_non_app_password_is_rejected() -> None:
    with pytest.raises(SourceAuthError):
        _resolver(Account(account_id=ACCOUNT_ID)).resolve(
            "alice@rosalind.test", "user-password"
        )


def test_unknown_or_inactive_account_is_rejected() -> None:
    with pytest.raises(SourceAuthError):
        _resolver(None).resolve("alice@rosalind.test", "app_secret")
    with pytest.raises(SourceAuthError):
        _resolver(
            Account(account_id=ACCOUNT_ID, status=AccountStatus.SUSPENDED)
        ).resolve("alice@rosalind.test", "app_secret")
