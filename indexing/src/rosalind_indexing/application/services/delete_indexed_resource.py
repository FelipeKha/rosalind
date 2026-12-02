"""Remove or invalidate the derived index for a permanently deleted resource."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from rosalind_indexing.application.ports.persistence import IndexingUnitOfWork


@dataclass(frozen=True, slots=True)
class DeletionOutcome:
    status: str  # deleted | stale
    deleted_chunks: int = 0


class DeleteIndexedResourceService:
    def delete(
        self,
        *,
        uow: IndexingUnitOfWork,
        resource_id: uuid.UUID,
        source_generation: int,
        reason: str,
    ) -> DeletionOutcome:
        current = uow.state.current(resource_id)
        if current is not None and source_generation < current[0]:
            return DeletionOutcome(status="stale")

        uow.state.mark_unavailable(
            resource_id=resource_id, source_generation=source_generation
        )
        deleted = uow.chunks.delete_for_resource(resource_id)
        uow.runs.mark_deleted(resource_id)
        uow.commit()
        return DeletionOutcome(status="deleted", deleted_chunks=deleted)
