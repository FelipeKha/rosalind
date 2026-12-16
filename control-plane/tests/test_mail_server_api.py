from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient
from rosalind_identity.application.authenticator import Authenticator
from rosalind_identity.domain.models import (
    Account,
    AccountStatus,
    VerifiedToken,
)
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError, RPCStatusCode

from rosalind_control_plane.adapters.inbound.http.app import create_app
from rosalind_control_plane.config import Settings
from rosalind_control_plane.domain.mail import MailEnvironment, MailEnvironmentStatus
from rosalind_control_plane.orchestration.contracts import (
    MailServerStatusOutcome,
    RestartMailServerInput,
)
from rosalind_control_plane.orchestration.workflows.mail_server import (
    RestartMailServerWorkflow,
)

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
        self, issuer: str, subject: str, mail_address: str | None = None
    ) -> Account:
        return Account(account_id=ACCOUNT_ID, status=AccountStatus.ACTIVE)

    def get(self, issuer: str, subject: str) -> Account | None:
        return None

    def resolve(self, issuer: str, subject: str) -> uuid.UUID:
        return ACCOUNT_ID

    def resolve_by_mail_address(self, mail_address: str) -> Account | None:
        return None


class FakeEnvironments:
    def resolve_for_account(self, account_id: uuid.UUID, requested: Any = None) -> Any:
        raise AssertionError("not used")


class FakeHandle:
    def __init__(self) -> None:
        self.signals: list[str] = []
        self.description: Any = None
        self.describe_error: Exception | None = RPCError(
            "not found", RPCStatusCode.NOT_FOUND, b""
        )
        self.result_value: Any = None
        self.result_error: Exception | None = None

    async def signal(self, name: str) -> None:
        self.signals.append(name)

    async def describe(self) -> Any:
        if self.describe_error is not None:
            raise self.describe_error
        return self.description

    async def result(self) -> Any:
        if self.result_error is not None:
            raise self.result_error
        return self.result_value


class FakeTemporal:
    def __init__(self) -> None:
        self.starts: list[dict[str, Any]] = []
        self.handles: dict[str, FakeHandle] = {}
        self.start_error: Exception | None = None
        self.inspect_outcome = MailServerStatusOutcome(
            environment_status="ready",
            runtime_status="running",
            healthy=True,
        )

    async def start_workflow(
        self, workflow: Any, request: Any = None, **kwargs: Any
    ) -> FakeHandle:
        if self.start_error is not None:
            raise self.start_error
        self.starts.append({"workflow": workflow, "request": request, **kwargs})
        handle = FakeHandle()
        handle.result_value = self.inspect_outcome
        return handle

    def get_workflow_handle(self, workflow_id: str) -> FakeHandle:
        return self.handles.setdefault(workflow_id, FakeHandle())


class FakeMailRegistry:
    def __init__(self, environment: MailEnvironment | None = None) -> None:
        self.environment = environment

    def find_live_for_account(self, account_id: uuid.UUID) -> MailEnvironment | None:
        return self.environment


def _environment(status: MailEnvironmentStatus) -> MailEnvironment:
    return MailEnvironment(
        environment_id=uuid.uuid4(),
        account_id=ACCOUNT_ID,
        status=status,
    )


def _client(temporal: FakeTemporal, registry: FakeMailRegistry) -> TestClient:
    authenticator = Authenticator(
        verifier=FakeVerifier(),
        accounts=FakeAccounts(),
        environments=FakeEnvironments(),
    )
    return TestClient(
        create_app(
            Settings(
                control_api_scope="rosalind-control-audience",
                control_api_audience="rosalind-control-api",
            ),
            authenticator=authenticator,
            registry=registry,
            temporal_client=temporal,
        )
    )


def _headers() -> dict[str, str]:
    return {"Authorization": "Bearer good"}


def test_mail_server_status_requires_authentication() -> None:
    with _client(FakeTemporal(), FakeMailRegistry()) as client:
        assert client.get("/api/mail/server/status").status_code == 401
        assert client.post("/api/mail/server/restart").status_code == 401


def test_mail_server_status_reports_not_provisioned() -> None:
    temporal = FakeTemporal()
    with _client(temporal, FakeMailRegistry()) as client:
        response = client.get("/api/mail/server/status", headers=_headers())

    assert response.status_code == 200
    assert response.json()["environment_status"] == "not_provisioned"
    assert response.json()["runtime_status"] == "missing"
    assert temporal.starts == []


def test_mail_server_status_reports_running_runtime() -> None:
    temporal = FakeTemporal()
    registry = FakeMailRegistry(_environment(MailEnvironmentStatus.READY))
    with _client(temporal, registry) as client:
        response = client.get("/api/mail/server/status", headers=_headers())

    assert response.status_code == 200
    assert response.json() == {
        "mail_address": "alice@rosalind.test",
        "environment_status": "ready",
        "runtime_status": "running",
        "healthy": True,
        "restarting": False,
        "detail": None,
        "error_code": None,
        "error_message": None,
    }
    assert len(temporal.starts) == 1


def test_mail_server_status_reports_restarting() -> None:
    temporal = FakeTemporal()
    registry = FakeMailRegistry(_environment(MailEnvironmentStatus.READY))
    handle = temporal.get_workflow_handle(f"restart-mail-server:{ACCOUNT_ID}")
    handle.describe_error = None
    handle.description = SimpleNamespace(status=SimpleNamespace(name="RUNNING"))
    with _client(temporal, registry) as client:
        response = client.get("/api/mail/server/status", headers=_headers())

    assert response.status_code == 200
    payload = response.json()
    assert payload["runtime_status"] == "restarting"
    assert payload["restarting"] is True
    assert temporal.starts == []


def test_mail_server_restart_starts_workflow_for_ready_environment() -> None:
    temporal = FakeTemporal()
    registry = FakeMailRegistry(_environment(MailEnvironmentStatus.READY))
    with _client(temporal, registry) as client:
        response = client.post("/api/mail/server/restart", headers=_headers())

    assert response.status_code == 200
    assert response.json()["status"] == "restarting"
    start = temporal.starts[0]
    assert start["workflow"] == RestartMailServerWorkflow.run
    assert isinstance(start["request"], RestartMailServerInput)
    assert start["request"].account_id == ACCOUNT_ID
    assert start["id"] == f"restart-mail-server:{ACCOUNT_ID}"


def test_mail_server_restart_reports_already_running() -> None:
    temporal = FakeTemporal()
    temporal.start_error = WorkflowAlreadyStartedError(
        "restart-mail-server", "RestartMailServerWorkflow"
    )
    registry = FakeMailRegistry(_environment(MailEnvironmentStatus.READY))
    with _client(temporal, registry) as client:
        response = client.post("/api/mail/server/restart", headers=_headers())

    assert response.status_code == 200
    assert response.json()["status"] == "already_restarting"


def test_mail_server_restart_rejects_missing_environment() -> None:
    temporal = FakeTemporal()
    with _client(temporal, FakeMailRegistry()) as client:
        response = client.post("/api/mail/server/restart", headers=_headers())

    assert response.status_code == 409
    assert temporal.starts == []


def test_mail_server_restart_rejects_suspended_environment() -> None:
    temporal = FakeTemporal()
    registry = FakeMailRegistry(_environment(MailEnvironmentStatus.SUSPENDED))
    with _client(temporal, registry) as client:
        response = client.post("/api/mail/server/restart", headers=_headers())

    assert response.status_code == 409
    assert temporal.starts == []
