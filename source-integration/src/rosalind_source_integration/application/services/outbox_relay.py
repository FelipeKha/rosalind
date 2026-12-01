"""Relay pending outbox events to the downstream orchestrator.

The relay lifts routing fields out of the stored payload into a shared
``EventEnvelope`` and publishes it. Each event is isolated: a publish failure
marks the event failed (attempt count + error) without blocking other events.
Consumers must still be idempotent because delivery can be at-least-once.
"""

from __future__ import annotations

import uuid

from rosalind_contracts import EventEnvelope, EventType, build_event, encode_event

from rosalind_source_integration.application.ports.publisher import EventPublisher
from rosalind_source_integration.application.ports.unit_of_work import UnitOfWork
from rosalind_source_integration.domain import OutboxEvent

_MAX_ERROR_CHARS = 500


class OutboxRelay:
    def __init__(self, publisher: EventPublisher) -> None:
        self._publisher = publisher

    async def relay(self, uow: UnitOfWork, *, limit: int = 100) -> int:
        published = 0
        for event in uow.outbox.list_pending(limit):
            try:
                envelope = encode_event(self._build_envelope(event))
                await self._publisher.publish(envelope)
            except Exception as exc:  # noqa: BLE001 - isolate per-event failures
                uow.outbox.mark_failed(event.id, _safe_error(exc))
                continue
            uow.outbox.mark_published(event.id)
            published += 1
        uow.commit()
        return published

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
