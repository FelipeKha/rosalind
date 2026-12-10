"""Relay pending outbox events to the downstream orchestrator.

The relay claims a bounded batch with safe leasing, lifts routing fields out of
the stored payload into a shared ``EventEnvelope``, and publishes it. Each event
is isolated: a publish failure is recorded (attempt count, error code, backoff)
without blocking other events, and events that cannot ever be dispatched are
quarantined instead of retried forever. Consumers must still be idempotent
because delivery is at-least-once.
"""

from __future__ import annotations

import os
import socket
import uuid
from datetime import UTC, datetime, timedelta

from rosalind_contracts import (
    ContractError,
    EventEnvelope,
    EventType,
    build_event,
    encode_event,
)

from rosalind_source_integration.application.ports.publisher import EventPublisher
from rosalind_source_integration.application.ports.unit_of_work import UnitOfWork
from rosalind_source_integration.domain import OutboxEvent
from rosalind_source_integration.observability import Metrics, get_metrics

_MAX_ERROR_CHARS = 500


class OutboxRelay:
    def __init__(
        self,
        publisher: EventPublisher,
        *,
        max_attempts: int = 10,
        retry_base_seconds: float = 5.0,
        retry_max_seconds: float = 3600.0,
        lease_seconds: float = 120.0,
        worker_id: str | None = None,
        metrics: Metrics | None = None,
    ) -> None:
        self._publisher = publisher
        self._max_attempts = max(1, max_attempts)
        self._retry_base_seconds = max(0.0, retry_base_seconds)
        self._retry_max_seconds = max(0.0, retry_max_seconds)
        self._lease_seconds = max(1.0, lease_seconds)
        self._worker_id = worker_id or (
            f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
        )
        self._metrics = metrics or get_metrics()

    async def relay(self, uow: UnitOfWork, *, limit: int = 100) -> int:
        published = 0
        events = uow.outbox.claim_batch(
            worker_id=self._worker_id,
            limit=limit,
            lease_seconds=self._lease_seconds,
        )
        self._metrics.outbox_claimed(len(events))
        for event in events:
            try:
                envelope = encode_event(self._build_envelope(event))
            except (ContractError, ValueError) as exc:
                uow.outbox.quarantine(
                    event.id,
                    error_code="invalid_event",
                    error=_safe_error(exc),
                )
                self._metrics.outbox_quarantined("invalid_event")
                continue
            try:
                await self._publisher.publish(envelope)
            except Exception as exc:  # noqa: BLE001 - isolate per-event failures
                self._record_failure(uow, event, exc)
                continue
            uow.outbox.mark_published(event.id)
            self._metrics.outbox_published(1)
            published += 1
        uow.commit()
        return published

    def _record_failure(
        self, uow: UnitOfWork, event: OutboxEvent, exc: Exception
    ) -> None:
        attempt = event.attempt_count + 1
        if attempt >= self._max_attempts:
            uow.outbox.quarantine(
                event.id,
                error_code="max_attempts",
                error=_safe_error(exc),
            )
            self._metrics.outbox_quarantined("max_attempts")
            return
        uow.outbox.release(
            event.id,
            error_code="publish_failed",
            error=_safe_error(exc),
            retry_at=datetime.now(UTC) + self._backoff(attempt),
        )
        self._metrics.outbox_failed(1)

    def _backoff(self, attempt: int) -> timedelta:
        delay = self._retry_base_seconds * (2 ** max(0, attempt - 1))
        return timedelta(seconds=min(delay, self._retry_max_seconds))

    def _build_envelope(self, event: OutboxEvent) -> EventEnvelope:
        payload = dict(event.payload)
        environment_id = _pop_uuid(payload, "environment_id")
        if environment_id is None:
            raise ValueError("outbox payload is missing environment_id")
        source_account_id = _pop_uuid(payload, "source_account_id")
        resource_id = _pop_uuid(payload, "resource_id")
        return build_event(
            EventType(event.event_type),
            environment_id=environment_id,
            source_account_id=source_account_id,
            resource_id=resource_id,
            occurred_at=event.created_at,
            payload=payload,
            event_id=event.id,
        )


def _pop_uuid(payload: dict[str, object], key: str) -> uuid.UUID | None:
    value = payload.pop(key, None)
    if value is None:
        return None
    return uuid.UUID(str(value))


def _safe_error(exc: Exception) -> str:
    return str(exc)[:_MAX_ERROR_CHARS]
