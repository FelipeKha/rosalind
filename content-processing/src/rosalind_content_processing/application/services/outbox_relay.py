"""Relay content outbox events to the indexing service.

Lifts routing fields out of the stored payload into a shared ``EventEnvelope``,
publishes it, and isolates per-event failures.
"""

from __future__ import annotations

import uuid

from rosalind_contracts import EventEnvelope, EventType, build_event, encode_event

from rosalind_content_processing.application.ports.extraction import (
    ContentUnitOfWork,
    OutboxRecord,
)
from rosalind_content_processing.application.ports.publisher import EventPublisher

_MAX_ERROR_CHARS = 500


class OutboxRelay:
    def __init__(self, publisher: EventPublisher) -> None:
        self._publisher = publisher

    async def relay(self, uow: ContentUnitOfWork, *, limit: int = 100) -> int:
        published = 0
        for event in uow.outbox.list_pending(limit):
            try:
                envelope = encode_event(self._build_envelope(event))
                await self._publisher.publish(envelope)
            except Exception as exc:  # noqa: BLE001 - isolate per-event failures
                uow.outbox.mark_failed(event.id, str(exc)[:_MAX_ERROR_CHARS])
                continue
            uow.outbox.mark_published(event.id)
            published += 1
        uow.commit()
        return published

    def _build_envelope(self, event: OutboxRecord) -> EventEnvelope:
        payload = dict(event.payload)
        environment_id = _pop_uuid(payload, "environment_id")
        if environment_id is None:
            raise ValueError("outbox payload is missing environment_id")
        return build_event(
            EventType(event.event_type),
            environment_id=environment_id,
            source_account_id=_pop_uuid(payload, "source_account_id"),
            resource_id=_pop_uuid(payload, "resource_id"),
            occurred_at=event.created_at,
            payload=payload,
            event_id=event.id,
        )


def _pop_uuid(payload: dict[str, object], key: str) -> uuid.UUID | None:
    value = payload.pop(key, None)
    if value is None:
        return None
    return uuid.UUID(str(value))
