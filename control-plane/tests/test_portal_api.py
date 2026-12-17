from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from rosalind_identity.application.authenticator import Authenticator
from rosalind_identity.domain.models import (
    Account,
    AccountStatus,
    VerifiedToken,
)

from rosalind_control_plane.adapters.inbound.http.app import create_app
from rosalind_control_plane.config import Settings
from rosalind_control_plane.domain.mail import MailEnvironment, MailEnvironmentStatus

ACCOUNT_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
ISSUER = "http://auth.rosalind.test/realms/rosalind"


class FakeVerifier:
    def verify(self, token: str) -> VerifiedToken | None:
        if token != "good":
            return None
        return VerifiedToken(
            issuer=ISSUER,
            subject="subject-1",
            scopes=frozenset({"rosalind-control-audience"}),
            preferred_username="alice@rosalind.test",
        )


class FakeAccounts:
    def resolve_or_provision(
        self,
        issuer: str,
        subject: str,
        mail_address: str | None = None,
    ) -> Account:
        return Account(account_id=ACCOUNT_ID, status=AccountStatus.ACTIVE)

    def get(self, issuer: str, subject: str) -> Account | None:
        return None

    def resolve(self, issuer: str, subject: str) -> uuid.UUID:
        return ACCOUNT_ID

    def resolve_by_mail_address(self, mail_address: str) -> Account | None:
        return None


class FakeEnvironments:
    def resolve_for_account(
        self, account_id: uuid.UUID, requested_environment_id: uuid.UUID | None = None
    ) -> Any:
        raise AssertionError("not used by the onboarding API")


class FakeRegistry:
    def __init__(self, status: MailEnvironmentStatus | None = None) -> None:
        self.environment = (
            None
            if status is None
            else MailEnvironment(
                environment_id=uuid.uuid4(),
                account_id=ACCOUNT_ID,
                status=status,
                failure_code=(
                    "MailProvisioningError"
                    if status is MailEnvironmentStatus.FAILED
                    else None
                ),
            )
        )

    def find_live_for_account(self, account_id: uuid.UUID) -> MailEnvironment | None:
        return self.environment


class FakeTemporal:
    def __init__(self) -> None:
        self.starts: list[dict[str, Any]] = []

    async def start_workflow(self, workflow: Any, request: Any, **kwargs: Any) -> None:
        self.starts.append({"workflow": workflow, "request": request, **kwargs})


def _settings() -> Settings:
    return Settings(
        control_api_scope="rosalind-control-audience",
        control_api_audience="rosalind-control-api",
        mail_domain="rosalind.test",
        mail_audience="stalwart-mail",
    )


def _client(registry: FakeRegistry, temporal: FakeTemporal) -> TestClient:
    authenticator = Authenticator(
        verifier=FakeVerifier(),
        accounts=FakeAccounts(),
        environments=FakeEnvironments(),
    )
    return TestClient(
        create_app(
            _settings(),
            authenticator=authenticator,
            registry=registry,
            temporal_client=temporal,
        )
    )


def _headers() -> dict[str, str]:
    return {"Authorization": "Bearer good"}


def test_portal_config_is_public() -> None:
    with _client(FakeRegistry(), FakeTemporal()) as client:
        response = client.get("/api/portal/config")

    assert response.status_code == 200
    assert response.json()["client_id"] == "rosalind-web"
    assert response.json()["bulwark_url"] == "https://mail.rosalind.test"
    assert response.json()["mcp_url"] == "https://mcp.rosalind.test"


def test_missing_token_is_unauthorized() -> None:
    with _client(FakeRegistry(), FakeTemporal()) as client:
        response = client.post("/api/mail/onboarding/ensure")

    assert response.status_code == 401


def test_bad_token_is_unauthorized() -> None:
    with _client(FakeRegistry(), FakeTemporal()) as client:
        response = client.post(
            "/api/mail/onboarding/ensure",
            headers={"Authorization": "Bearer bad"},
        )

    assert response.status_code == 401


def test_ensure_starts_when_no_environment_exists() -> None:
    temporal = FakeTemporal()
    with _client(FakeRegistry(), temporal) as client:
        response = client.post("/api/mail/onboarding/ensure", headers=_headers())

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "requested"
    assert payload["mail_address"] == "alice@rosalind.test"
    assert len(temporal.starts) == 1
    start = temporal.starts[0]
    assert start["id"] == f"provision-mail:{ACCOUNT_ID}"
    assert start["request"].username == "alice"


@pytest.mark.parametrize(
    "environment_status",
    [
        MailEnvironmentStatus.REQUESTED,
        MailEnvironmentStatus.PROVISIONING,
        MailEnvironmentStatus.READY,
        MailEnvironmentStatus.SUSPENDED,
        MailEnvironmentStatus.DELETING,
    ],
)
def test_ensure_does_not_restart_active_or_terminal_environments(
    environment_status: MailEnvironmentStatus,
) -> None:
    temporal = FakeTemporal()
    registry = FakeRegistry(environment_status)
    with _client(registry, temporal) as client:
        response = client.post("/api/mail/onboarding/ensure", headers=_headers())

    assert response.status_code == 200
    assert temporal.starts == []
    assert response.json()["status"] == environment_status.value


def test_ensure_retries_failed_environment() -> None:
    temporal = FakeTemporal()
    registry = FakeRegistry(MailEnvironmentStatus.FAILED)
    with _client(registry, temporal) as client:
        response = client.post("/api/mail/onboarding/ensure", headers=_headers())

    assert response.status_code == 200
    assert response.json()["status"] == "failed"
    assert response.json()["failure_code"] == "MailProvisioningError"
    assert len(temporal.starts) == 1
    assert ":retry:" in temporal.starts[0]["id"]


def test_status_reports_ready() -> None:
    with _client(FakeRegistry(MailEnvironmentStatus.READY), FakeTemporal()) as client:
        response = client.get("/api/mail/onboarding/status", headers=_headers())

    assert response.status_code == 200
    assert response.json()["ready"] is True
    assert response.json()["status"] == "ready"
    assert response.json()["mail_address"] == "alice@rosalind.test"


def test_status_without_environment_is_requested() -> None:
    with _client(FakeRegistry(), FakeTemporal()) as client:
        response = client.get("/api/mail/onboarding/status", headers=_headers())

    assert response.status_code == 200
    assert response.json()["ready"] is False
    assert response.json()["status"] == "requested"
