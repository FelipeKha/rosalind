"""Client for the existing control-plane ingestion orchestration endpoints."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx


class ControlPlaneError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class ControlPlaneSettings:
    base_url: str
    bearer_token: str
    timeout: float = 30.0


class ControlPlaneClient:
    def __init__(
        self,
        settings: ControlPlaneSettings,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._client = httpx.Client(
            base_url=settings.base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {settings.bearer_token}"},
            timeout=settings.timeout,
            transport=transport,
        )

    def __enter__(self) -> ControlPlaneClient:
        return self

    def __exit__(self, *_: object) -> None:
        self._client.close()

    def _request(self, method: str, path: str) -> dict[str, Any]:
        try:
            response = self._client.request(method, path)
        except httpx.HTTPError as exc:
            raise ControlPlaneError(
                f"control-plane {method} {path} failed: {type(exc).__name__}"
            ) from exc
        if response.status_code >= 400:
            detail = ""
            try:
                payload = response.json()
                if isinstance(payload, dict):
                    detail = str(payload.get("detail", ""))[:200]
            except ValueError:
                pass
            suffix = f": {detail}" if detail else ""
            raise ControlPlaneError(
                f"control-plane {method} {path} returned HTTP "
                f"{response.status_code}{suffix}",
                status_code=response.status_code,
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ControlPlaneError(
                f"control-plane {method} {path} returned non-JSON"
            ) from exc
        if not isinstance(payload, dict):
            raise ControlPlaneError(
                f"control-plane {method} {path} returned a non-object"
            )
        return payload

    def health(self) -> dict[str, Any]:
        return self._request("GET", "/health")

    def start_ingestion(self) -> dict[str, Any]:
        return self._request("POST", "/api/ingestion/start")

    def start_sync(self) -> dict[str, Any]:
        return self._request("POST", "/api/sync/start")

    def sync_now(self) -> dict[str, Any]:
        return self._request("POST", "/api/sync/now")

    def ingestion_status(self) -> dict[str, Any]:
        return self._request("GET", "/api/ingestion/status")

    def sync_status(self) -> dict[str, Any]:
        return self._request("GET", "/api/sync/status")

    def ensure_mail(self) -> dict[str, Any]:
        return self._request("POST", "/api/mail/onboarding/ensure")

    def mail_status(self) -> dict[str, Any]:
        return self._request("GET", "/api/mail/onboarding/status")


_FAILED_WORKFLOW_STATES = frozenset(
    {"failed", "terminated", "canceled", "cancelled", "timed_out"}
)


def provision_mail(
    client: ControlPlaneClient,
    *,
    timeout_seconds: float = 600.0,
    poll_seconds: float = 2.0,
) -> dict[str, Any]:
    """Trigger or observe isolated mail-environment provisioning."""

    client.ensure_mail()
    deadline = time.monotonic() + timeout_seconds
    while True:
        status = client.mail_status()
        state = str(status.get("status", "requested")).lower()
        if state == "ready":
            return status
        if state in ("failed", "deleted", "suspended"):
            code = status.get("failure_code")
            suffix = f" ({code})" if code else ""
            raise ControlPlaneError(
                f"mail environment ended with status {state}{suffix}"
            )
        if time.monotonic() >= deadline:
            raise ControlPlaneError(
                f"mail environment did not become ready within "
                f"{timeout_seconds:g}s (status {state})"
            )
        time.sleep(poll_seconds)


def trigger_ingestion(
    client: ControlPlaneClient,
    *,
    timeout_seconds: float = 120.0,
    poll_seconds: float = 2.0,
) -> dict[str, Any]:
    """Prepare ingestion, wake the sync loop, and return its status."""

    client.start_ingestion()
    deadline = time.monotonic() + timeout_seconds
    while True:
        status = client.ingestion_status()
        preparation = str(status.get("preparation_status", "not_started")).lower()
        if preparation == "completed":
            break
        if preparation in _FAILED_WORKFLOW_STATES:
            raise ControlPlaneError(
                f"ingestion preparation ended with status {preparation}"
            )
        if time.monotonic() >= deadline:
            raise ControlPlaneError(
                f"ingestion preparation timed out in status {preparation}"
            )
        time.sleep(poll_seconds)

    sync_state = str(status.get("sync_status", "not_started")).lower()
    if sync_state == "not_started":
        client.start_sync()
    retry_deadline = time.monotonic() + min(timeout_seconds, 15.0)
    while True:
        try:
            client.sync_now()
            break
        except ControlPlaneError as exc:
            if exc.status_code != 404:
                raise
            if sync_state == "not_started":
                client.start_sync()
            if time.monotonic() >= retry_deadline:
                raise ControlPlaneError(
                    "sync workflow did not become available for signalling"
                ) from exc
            time.sleep(max(0.05, min(poll_seconds, 1.0)))
    return client.sync_status()
