"""Purge derived content for a permanently deleted source email."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from rosalind_contracts import ContentResourceDeleted, EventType

from rosalind_content_processing.application.ports.environments import (
    DataEnvironment,
)
from rosalind_content_processing.application.ports.extraction import (
    ContentUnitOfWork,
)


@dataclass(frozen=True, slots=True)
class PurgeOutcome:
    status: str


class PurgeContentService:
    def purge(
        self,
        *,
        uow: ContentUnitOfWork,
        environment: DataEnvironment,
        resource_id: uuid.UUID,
        source_generation: int,
        reason: str,
    ) -> PurgeOutcome:
        uow.purge.purge_resource(
            resource_id=resource_id,
            source_generation=source_generation,
            reason=reason,
        )
        payload = ContentResourceDeleted(
            source_generation=source_generation, purge_status="completed"
        ).to_dict()
        payload.update(
            {
                "environment_id": str(environment.id),
                "resource_id": str(resource_id),
            }
        )
        uow.outbox.enqueue(
            event_type=EventType.CONTENT_RESOURCE_DELETED.value,
            aggregate_type="email",
            aggregate_id=resource_id,
            aggregate_generation=source_generation,
            payload=payload,
        )
        uow.commit()
        return PurgeOutcome(status="completed")
