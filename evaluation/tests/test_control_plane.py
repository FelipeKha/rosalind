from __future__ import annotations

import httpx
import pytest

from rag_eval.control_plane import (
    ControlPlaneClient,
    ControlPlaneError,
    ControlPlaneSettings,
    provision_mail,
    trigger_ingestion,
)


def _client(handler: httpx.MockTransport) -> ControlPlaneClient:
    return ControlPlaneClient(
        ControlPlaneSettings("https://api.test", "not-printed"),
        transport=handler,
    )


def test_triggers_existing_ingestion_and_sync_endpoints() -> None:
    calls: list[tuple[str, str]] = []
    status_reads = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal status_reads
        calls.append((request.method, request.url.path))
        if request.url.path == "/api/ingestion/start":
            return httpx.Response(200, json={"status": "started"})
        if request.url.path == "/api/ingestion/status":
            status_reads += 1
            preparation = "running" if status_reads == 1 else "completed"
            return httpx.Response(
                200,
                json={
                    "preparation_status": preparation,
                    "sync_status": "not_started",
                },
            )
        if request.url.path == "/api/sync/start":
            return httpx.Response(200, json={"status": "started"})
        if request.url.path == "/api/sync/now":
            return httpx.Response(200, json={"signal": "sync_now"})
        if request.url.path == "/api/sync/status":
            return httpx.Response(200, json={"status": "running"})
        raise AssertionError(request.url.path)

    with _client(httpx.MockTransport(handler)) as client:
        status = trigger_ingestion(client, poll_seconds=0)
    assert status["status"] == "running"
    assert calls == [
        ("POST", "/api/ingestion/start"),
        ("GET", "/api/ingestion/status"),
        ("GET", "/api/ingestion/status"),
        ("POST", "/api/sync/start"),
        ("POST", "/api/sync/now"),
        ("GET", "/api/sync/status"),
    ]


def test_provisions_mail_through_existing_onboarding_api() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/api/mail/onboarding/ensure":
            return httpx.Response(200, json={"status": "provisioning"})
        if request.url.path == "/api/mail/onboarding/status":
            return httpx.Response(200, json={"status": "ready", "ready": True})
        raise AssertionError(request.url.path)

    with _client(httpx.MockTransport(handler)) as client:
        status = provision_mail(client, poll_seconds=0)
    assert status["ready"] is True
    assert calls == [
        "/api/mail/onboarding/ensure",
        "/api/mail/onboarding/status",
    ]


def test_failed_preparation_stops_before_sync() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/ingestion/start":
            return httpx.Response(200, json={"status": "started"})
        if request.url.path == "/api/ingestion/status":
            return httpx.Response(
                200,
                json={"preparation_status": "failed", "sync_status": "not_started"},
            )
        raise AssertionError(request.url.path)

    with _client(httpx.MockTransport(handler)) as client:
        with pytest.raises(ControlPlaneError, match="failed"):
            trigger_ingestion(client, poll_seconds=0)
