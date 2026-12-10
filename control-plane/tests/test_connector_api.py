from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient
from rosalind_identity.application.authenticator import Authenticator
from rosalind_identity.domain.models import (
    Account,
    AccountStatus,
    VerifiedToken,
)

from rosalind_control_plane.adapters.inbound.http.app import create_app
from rosalind_control_plane.application.ports.connectors import ConnectorGrant
from rosalind_control_plane.config import Settings

ACCOUNT_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
OTHER_ACCOUNT_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")
CONNECTION_ID = uuid.UUID("33333333-3333-3333-3333-333333333333")
ISSUER = "http://auth.rosalind.test/realms/rosalind"


class FakeVerifier:
    def verify(self, token: str) -> VerifiedToken | None:
        if token != "good":
            return None
        return VerifiedToken(
            issuer=ISSUER,
            subject="subject-1",
            scopes=frozenset({"rosalind-control-audience"}),
        )


class FakeAccounts:
    def resolve(self, issuer: str, subject: str) -> uuid.UUID:
        return ACCOUNT_ID

    def resolve_or_provision(
        self, issuer: str, subject: str, mail_address: str | None = None
    ) -> Account:
        return Account(account_id=ACCOUNT_ID, status=AccountStatus.ACTIVE)

    def get(self, issuer: str, subject: str) -> Account | None:
        return None

    def resolve_by_mail_address(self, mail_address: str) -> Account | None:
        return None


class FakeEnvironments:
    def resolve_for_account(
        self, account_id: uuid.UUID, requested_environment_id: uuid.UUID | None = None
    ) -> Any:
        raise AssertionError("not used by the connector API")


class FakeConnectorRegistry:
    def __init__(self) -> None:
        self.grants = {
            CONNECTION_ID: ConnectorGrant(
                connection_id=CONNECTION_ID,
                account_id=ACCOUNT_ID,
                oauth_client_id="rosalind-mcp",
                client_display_name="Test client",
                granted_scopes=frozenset({"email:search", "email:read"}),
                status="active",
                created_at=datetime(2026, 1, 1, tzinfo=UTC),
                last_used_at=None,
                revoked_at=None,
                revocation_reason=None,
            )
        }

    def list_for_account(self, account_id: uuid.UUID) -> tuple[ConnectorGrant, ...]:
        return tuple(
            grant for grant in self.grants.values() if grant.account_id == account_id
        )

    def get(self, connection_id: uuid.UUID) -> ConnectorGrant | None:
        return self.grants.get(connection_id)

    def revoke(
        self, connection_id: uuid.UUID, account_id: uuid.UUID, reason: str
    ) -> bool:
        grant = self.grants.get(connection_id)
        if grant is None or grant.account_id != account_id:
            return False
        return True


def _client(registry: FakeConnectorRegistry) -> TestClient:
    authenticator = Authenticator(
        verifier=FakeVerifier(),
        accounts=FakeAccounts(),
        environments=FakeEnvironments(),
    )
    return TestClient(
        create_app(
            Settings(control_api_scope="rosalind-control-audience"),
            authenticator=authenticator,
            registry=object(),
            connector_registry=registry,
            temporal_client=object(),
        )
    )


def _headers() -> dict[str, str]:
    return {"Authorization": "Bearer good"}


def test_list_connectors_returns_only_owned_grants() -> None:
    registry = FakeConnectorRegistry()
    registry.grants[uuid.uuid4()] = ConnectorGrant(
        connection_id=uuid.uuid4(),
        account_id=OTHER_ACCOUNT_ID,
        oauth_client_id="rosalind-mcp",
        client_display_name=None,
        granted_scopes=frozenset({"email:search"}),
        status="active",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        last_used_at=None,
        revoked_at=None,
        revocation_reason=None,
    )
    with _client(registry) as client:
        response = client.get("/api/connectors", headers=_headers())

    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 1
    assert payload[0]["connection_id"] == str(CONNECTION_ID)
    assert payload[0]["granted_scopes"] == ["email:read", "email:search"]


def test_revoke_connector_is_scoped_to_owner() -> None:
    registry = FakeConnectorRegistry()
    with _client(registry) as client:
        missing = client.delete(f"/api/connectors/{uuid.uuid4()}", headers=_headers())
        revoked = client.delete(f"/api/connectors/{CONNECTION_ID}", headers=_headers())

    assert missing.status_code == 404
    assert revoked.status_code == 204


def test_connectors_require_authentication() -> None:
    with _client(FakeConnectorRegistry()) as client:
        response = client.get("/api/connectors")
    assert response.status_code == 401
