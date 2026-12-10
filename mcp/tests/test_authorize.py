from __future__ import annotations

import uuid

import pytest
from rosalind_contracts import SCOPE_EMAIL_READ, SCOPE_EMAIL_SEARCH
from rosalind_identity import Account, AccountStatus, VerifiedToken

from rosalind_mcp.application.authorize import ConnectorAuthorizer
from rosalind_mcp.domain.connector import ConnectorDenied, ConnectorGrant

ACCOUNT_ID = uuid.uuid4()


class FakeAccounts:
    def __init__(self, status: AccountStatus = AccountStatus.ACTIVE) -> None:
        self._status = status

    def resolve_or_provision(
        self, issuer: str, subject: str, mail_address: str | None = None
    ) -> Account:
        return Account(account_id=ACCOUNT_ID, status=self._status)


class FakeGrants:
    def __init__(
        self,
        *,
        status: str = "active",
        scopes: frozenset[str] | None = None,
    ) -> None:
        self._status = status
        self._scopes = scopes if scopes is not None else frozenset({SCOPE_EMAIL_SEARCH})
        self.calls: list[dict[str, object]] = []

    def activate(
        self,
        *,
        connection_id: uuid.UUID,
        account_id: uuid.UUID,
        keycloak_subject: str,
        oauth_client_id: str,
        scopes: frozenset[str],
    ) -> ConnectorGrant:
        self.calls.append(
            {
                "connection_id": connection_id,
                "account_id": account_id,
                "keycloak_subject": keycloak_subject,
                "oauth_client_id": oauth_client_id,
                "scopes": scopes,
            }
        )
        return ConnectorGrant(
            connection_id=connection_id,
            account_id=account_id,
            oauth_client_id=oauth_client_id,
            granted_scopes=self._scopes,
            status=self._status,
        )

    def get_active(
        self, connection_id: uuid.UUID, account_id: uuid.UUID
    ) -> ConnectorGrant | None:
        return None


def _token(**overrides: object) -> VerifiedToken:
    values: dict[str, object] = {
        "issuer": "issuer",
        "subject": "subject-1",
        "client_id": "rosalind-mcp",
        "scopes": frozenset({SCOPE_EMAIL_SEARCH, SCOPE_EMAIL_READ, "rag:query"}),
        "session_id": "session-1",
    }
    values.update(overrides)
    return VerifiedToken(**values)  # type: ignore[arg-type]


def _authorizer(
    *,
    grants: FakeGrants | None = None,
    account_status: AccountStatus = AccountStatus.ACTIVE,
) -> ConnectorAuthorizer:
    return ConnectorAuthorizer(
        accounts=FakeAccounts(account_status),
        grants=grants or FakeGrants(),
    )


def test_authorize_intersects_token_and_grant_scopes() -> None:
    context = _authorizer().authorize(_token())

    assert context.account_id == ACCOUNT_ID
    assert context.scopes == frozenset({SCOPE_EMAIL_SEARCH})
    assert context.oauth_client_id == "rosalind-mcp"


def test_revoked_grant_denies() -> None:
    with pytest.raises(ConnectorDenied):
        _authorizer(grants=FakeGrants(status="revoked")).authorize(_token())


def test_suspended_account_denies() -> None:
    with pytest.raises(ConnectorDenied):
        _authorizer(account_status=AccountStatus.SUSPENDED).authorize(_token())


def test_connection_id_is_stable_and_session_scoped() -> None:
    first = _authorizer().authorize(_token())
    second = _authorizer().authorize(_token())
    other_session = _authorizer().authorize(_token(session_id="session-2"))

    assert first.connection_id == second.connection_id
    assert first.connection_id != other_session.connection_id
