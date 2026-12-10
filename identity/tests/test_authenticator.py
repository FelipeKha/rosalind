from __future__ import annotations

import uuid

import pytest

from rosalind_identity.application.authenticator import Authenticator
from rosalind_identity.domain.errors import (
    EnvironmentNotFoundError,
    InactiveAccountError,
    InvalidTokenError,
    MissingScopeError,
)
from rosalind_identity.domain.models import (
    Account,
    AccountStatus,
    Principal,
    ResolvedEnvironment,
    VerifiedToken,
)

ACCOUNT_ID = uuid.uuid4()
ENVIRONMENT_ID = uuid.uuid4()


class FakeVerifier:
    def __init__(self, token: VerifiedToken | None) -> None:
        self._token = token

    def verify(self, token: str) -> VerifiedToken | None:
        return self._token


class FakeAccounts:
    def __init__(self, account: Account | None) -> None:
        self._account = account
        self.mail_address: str | None = None

    def resolve(self, issuer: str, subject: str) -> uuid.UUID:
        return self.resolve_or_provision(issuer, subject).account_id

    def resolve_or_provision(
        self, issuer: str, subject: str, mail_address: str | None = None
    ) -> Account:
        self.mail_address = mail_address
        assert self._account is not None
        return self._account

    def get(self, issuer: str, subject: str) -> Account | None:
        return self._account

    def resolve_by_mail_address(self, mail_address: str) -> Account | None:
        return None


class FakeEnvironments:
    def __init__(self, environment: ResolvedEnvironment | None) -> None:
        self._environment = environment

    def resolve_for_account(
        self,
        account_id: uuid.UUID,
        requested_environment_id: uuid.UUID | None = None,
    ) -> ResolvedEnvironment:
        if self._environment is None:
            raise EnvironmentNotFoundError(str(account_id))
        return self._environment


def _authenticator(
    *,
    token: VerifiedToken | None = None,
    account: Account | None = None,
    environment: ResolvedEnvironment | None = None,
) -> Authenticator:
    return Authenticator(
        verifier=FakeVerifier(token),
        accounts=FakeAccounts(account),
        environments=FakeEnvironments(environment),
    )


def test_authenticate_maps_identity_to_account() -> None:
    authenticator = _authenticator(
        token=VerifiedToken(
            issuer="issuer", subject="subject", scopes=frozenset({"r"})
        ),
        account=Account(account_id=ACCOUNT_ID),
    )
    principal = authenticator.authenticate("token", required_scope="r")

    assert principal.account_id == ACCOUNT_ID
    assert principal.issuer == "issuer"
    assert principal.subject == "subject"


def test_preferred_username_is_passed_as_mail_address() -> None:
    accounts = FakeAccounts(Account(account_id=ACCOUNT_ID))
    authenticator = Authenticator(
        verifier=FakeVerifier(
            VerifiedToken(
                issuer="issuer",
                subject="subject",
                preferred_username="alice@rosalind.test",
            )
        ),
        accounts=accounts,
        environments=FakeEnvironments(None),
    )

    principal = authenticator.authenticate("token")

    assert accounts.mail_address == "alice@rosalind.test"
    assert principal.mail_address == "alice@rosalind.test"


def test_missing_token_is_rejected() -> None:
    authenticator = _authenticator(account=Account(account_id=ACCOUNT_ID))
    with pytest.raises(InvalidTokenError):
        authenticator.authenticate(None)


def test_invalid_token_is_rejected() -> None:
    authenticator = _authenticator(account=Account(account_id=ACCOUNT_ID))
    with pytest.raises(InvalidTokenError):
        authenticator.authenticate("bad")


def test_missing_scope_is_rejected() -> None:
    authenticator = _authenticator(
        token=VerifiedToken(issuer="issuer", subject="subject"),
        account=Account(account_id=ACCOUNT_ID),
    )
    with pytest.raises(MissingScopeError):
        authenticator.authenticate("token", required_scope="rag:query")


def test_inactive_account_is_rejected() -> None:
    authenticator = _authenticator(
        token=VerifiedToken(issuer="issuer", subject="subject"),
        account=Account(account_id=ACCOUNT_ID, status=AccountStatus.SUSPENDED),
    )
    with pytest.raises(InactiveAccountError):
        authenticator.authenticate("token")


def test_dev_principal_bypasses_token_verification() -> None:
    dev = Principal(account_id=ACCOUNT_ID, issuer="local", subject="anonymous")
    authenticator = Authenticator(
        verifier=FakeVerifier(None),
        accounts=FakeAccounts(None),
        environments=FakeEnvironments(None),
        dev_principal=dev,
    )
    assert authenticator.authenticate(None) == dev


def test_resolve_environment_uses_account() -> None:
    environment = ResolvedEnvironment(
        environment_id=ENVIRONMENT_ID,
        deployment_type="local",
        database_locator="rosalind_user_1",
        secret_ref="secret/env/1",
    )
    authenticator = _authenticator(
        account=Account(account_id=ACCOUNT_ID), environment=environment
    )
    principal = Principal(account_id=ACCOUNT_ID, issuer="issuer", subject="subject")

    resolved = authenticator.resolve_environment(principal)

    assert resolved.environment_id == ENVIRONMENT_ID
