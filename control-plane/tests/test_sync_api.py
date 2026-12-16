from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from rosalind_identity.application.authenticator import Authenticator
from rosalind_identity.domain.errors import EnvironmentNotActiveError
from rosalind_identity.domain.models import (
    Account,
    AccountStatus,
    ResolvedEnvironment,
    VerifiedToken,
)
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError, RPCStatusCode

from rosalind_control_plane.adapters.inbound.http.app import create_app
from rosalind_control_plane.config import Settings

ACCOUNT_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
ENVIRONMENT_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")
MIGRATION_ID = uuid.UUID("33333333-3333-3333-3333-333333333333")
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
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    def resolve_for_account(
        self, account_id: uuid.UUID, requested_environment_id: uuid.UUID | None = None
    ) -> ResolvedEnvironment:
        if self.error is not None:
            raise self.error
        return ResolvedEnvironment(
            environment_id=ENVIRONMENT_ID,
            deployment_type="local",
            database_locator="rosalind_env_test",
            secret_ref="env/test",
        )


class FakeHandle:
    def __init__(self) -> None:
        self.signals: list[str] = []
        self.description: Any = None
        self.describe_error: Exception | None = None

    async def signal(self, name: str) -> None:
        self.signals.append(name)

    async def describe(self) -> Any:
        if self.describe_error is not None:
            raise self.describe_error
        return self.description


class FakeTemporal:
    def __init__(self) -> None:
        self.starts: list[dict[str, Any]] = []
        self.handles: dict[str, FakeHandle] = {}
        self.start_error: Exception | None = None

    async def start_workflow(
        self, workflow: Any, request: Any = None, **kwargs: Any
    ) -> None:
        if self.start_error is not None:
            raise self.start_error
        self.starts.append({"workflow": workflow, "request": request, **kwargs})

    def get_workflow_handle(self, workflow_id: str) -> FakeHandle:
        return self.handles.setdefault(workflow_id, FakeHandle())


class FakeMailRegistry:
    def find_live_for_account(self, account_id: uuid.UUID) -> None:
        return None


def _client(
    temporal: FakeTemporal, environments: FakeEnvironments | None = None
) -> TestClient:
    authenticator = Authenticator(
        verifier=FakeVerifier(),
        accounts=FakeAccounts(),
        environments=environments or FakeEnvironments(),
    )
    return TestClient(
        create_app(
            Settings(
                control_api_scope="rosalind-control-audience",
                control_api_audience="rosalind-control-api",
            ),
            authenticator=authenticator,
            registry=FakeMailRegistry(),
            temporal_client=temporal,
        )
    )


def _headers() -> dict[str, str]:
    return {"Authorization": "Bearer good"}


def test_missing_token_is_unauthorized() -> None:
    with _client(FakeTemporal()) as client:
        assert client.post("/api/sync/start").status_code == 401


def test_start_uses_server_derived_workflow_id_and_environment() -> None:
    temporal = FakeTemporal()
    with _client(temporal) as client:
        response = client.post("/api/sync/start", headers=_headers())

    assert response.status_code == 200
    assert response.json()["status"] == "started"
    assert len(temporal.starts) == 1
    start = temporal.starts[0]
    assert start["workflow"] == "SourceAccountWorkflow"
    assert start["id"] == f"source-account:{ACCOUNT_ID}"
    assert start["task_queue"] == "source-jmap-io"
    assert start["request"]["environment_id"] == str(ENVIRONMENT_ID)
    assert start["request"]["account_id"] == str(ACCOUNT_ID)


def test_start_is_idempotent_when_already_running() -> None:
    temporal = FakeTemporal()
    temporal.start_error = WorkflowAlreadyStartedError("wf", "SourceAccountWorkflow")
    with _client(temporal) as client:
        response = client.post("/api/sync/start", headers=_headers())

    assert response.status_code == 200
    assert response.json()["status"] == "started"


def test_start_rejects_inactive_environment() -> None:
    temporal = FakeTemporal()
    environments = FakeEnvironments(EnvironmentNotActiveError("suspended"))
    with _client(temporal, environments) as client:
        response = client.post("/api/sync/start", headers=_headers())

    assert response.status_code == 409
    assert temporal.starts == []


@pytest.mark.parametrize("action", ["pause", "resume", "stop"])
def test_signal_actions_are_forwarded(action: str) -> None:
    temporal = FakeTemporal()
    with _client(temporal) as client:
        response = client.post(f"/api/sync/{action}", headers=_headers())

    assert response.status_code == 200
    handle = temporal.handles[f"source-account:{ACCOUNT_ID}"]
    assert handle.signals == [action]


def test_sync_now_signal_name_is_forwarded() -> None:
    temporal = FakeTemporal()
    with _client(temporal) as client:
        response = client.post("/api/sync/now", headers=_headers())

    assert response.status_code == 200
    handle = temporal.handles[f"source-account:{ACCOUNT_ID}"]
    assert handle.signals == ["sync_now"]


def test_ingestion_start_starts_prepare_workflow() -> None:
    temporal = FakeTemporal()
    with _client(temporal) as client:
        response = client.post("/api/ingestion/start", headers=_headers())

    assert response.status_code == 200
    assert response.json()["status"] == "started"
    start = temporal.starts[0]
    assert start["workflow"] == "PrepareIngestionWorkflow"
    assert start["id"] == f"prepare-ingestion:{ACCOUNT_ID}"
    assert start["task_queue"] == "migrations"
    assert start["request"] == {
        "account_id": str(ACCOUNT_ID),
        "mail_address": "alice@rosalind.test",
        "poll_seconds": 300,
    }


def test_ingestion_status_reports_workflow_states() -> None:
    temporal = FakeTemporal()
    description = SimpleNamespace(status=SimpleNamespace(name="RUNNING"))
    temporal.handles[f"prepare-ingestion:{ACCOUNT_ID}"] = FakeHandle()
    temporal.handles[f"prepare-ingestion:{ACCOUNT_ID}"].description = description
    temporal.handles[f"source-account:{ACCOUNT_ID}"] = FakeHandle()
    temporal.handles[f"source-account:{ACCOUNT_ID}"].description = description
    with _client(temporal) as client:
        response = client.get("/api/ingestion/status", headers=_headers())

    assert response.status_code == 200
    assert response.json() == {
        "mail_address": "alice@rosalind.test",
        "mail_status": "requested",
        "mail_ready": False,
        "preparation_status": "running",
        "sync_status": "running",
    }


def test_signal_without_workflow_returns_not_found() -> None:
    temporal = FakeTemporal()
    temporal.handles[f"source-account:{ACCOUNT_ID}"] = FakeHandle()
    temporal.handles[f"source-account:{ACCOUNT_ID}"].signals = []

    class FailingHandle(FakeHandle):
        async def signal(self, name: str) -> None:
            raise RPCError("not found", RPCStatusCode.NOT_FOUND, b"")

    temporal.handles[f"source-account:{ACCOUNT_ID}"] = FailingHandle()
    with _client(temporal) as client:
        response = client.post("/api/sync/pause", headers=_headers())

    assert response.status_code == 404


def test_status_reports_not_started() -> None:
    temporal = FakeTemporal()
    handle = temporal.get_workflow_handle(f"source-account:{ACCOUNT_ID}")
    handle.describe_error = RPCError("not found", RPCStatusCode.NOT_FOUND, b"")
    with _client(temporal) as client:
        response = client.get("/api/sync/status", headers=_headers())

    assert response.status_code == 200
    assert response.json()["status"] == "not_started"


def test_reprocess_starts_maintenance_workflow() -> None:
    temporal = FakeTemporal()
    with _client(temporal) as client:
        response = client.post(
            "/api/reprocess",
            headers=_headers(),
            json={"migration_id": str(MIGRATION_ID), "activate": False},
        )

    assert response.status_code == 200
    assert response.json()["status"] == "started"
    start = temporal.starts[0]
    assert start["workflow"] == "ReprocessEnvironmentWorkflow"
    assert start["id"] == f"reprocess:{ENVIRONMENT_ID}:{MIGRATION_ID}"
    assert start["task_queue"] == "maintenance"
    assert start["request"]["activate"] is False
    assert start["request"]["environment_id"] == str(ENVIRONMENT_ID)


def test_reprocess_status_reports_not_started() -> None:
    temporal = FakeTemporal()
    handle = temporal.get_workflow_handle(f"reprocess:{ENVIRONMENT_ID}:{MIGRATION_ID}")
    handle.describe_error = RPCError("not found", RPCStatusCode.NOT_FOUND, b"")
    with _client(temporal) as client:
        response = client.get(f"/api/reprocess/{MIGRATION_ID}", headers=_headers())

    assert response.status_code == 200
    assert response.json()["status"] == "not_started"


def test_reprocess_rejects_inactive_environment() -> None:
    temporal = FakeTemporal()
    environments = FakeEnvironments(EnvironmentNotActiveError("suspended"))
    with _client(temporal, environments) as client:
        response = client.post(
            "/api/reprocess",
            headers=_headers(),
            json={"migration_id": str(MIGRATION_ID)},
        )

    assert response.status_code == 409
    assert temporal.starts == []


def test_reprocess_requires_token() -> None:
    with _client(FakeTemporal()) as client:
        response = client.post(
            "/api/reprocess", json={"migration_id": str(MIGRATION_ID)}
        )

    assert response.status_code == 401


def test_status_reports_running() -> None:
    temporal = FakeTemporal()
    handle = temporal.get_workflow_handle(f"source-account:{ACCOUNT_ID}")
    handle.description = SimpleNamespace(
        status=SimpleNamespace(name="RUNNING"),
        run_id="run-1",
        start_time=datetime(2026, 12, 10, tzinfo=UTC),
    )
    with _client(temporal) as client:
        response = client.get("/api/sync/status", headers=_headers())

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "running"
    assert payload["run_id"] == "run-1"
    assert payload["workflow_id"] == f"source-account:{ACCOUNT_ID}"
