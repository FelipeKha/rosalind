"""Narrow persistence ports for source use cases.

The concrete unit of work in ``adapters.outbound.persistence`` satisfies these
protocols structurally, so application services never import adapter code.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

from rosalind_source_integration.domain import OutboxEvent


@dataclass(frozen=True, slots=True)
class EmailCaptureView:
    """Read-only projection of the fields raw capture needs."""

    id: uuid.UUID
    source_account_id: uuid.UUID
    source_email_id: str
    source_blob_id: str | None
    source_status: str
    source_generation: int
    raw_capture_status: str
    raw_object_key: str | None
    raw_sha256: str | None


class EmailRepositoryPort(Protocol):
    def get_capture_view(self, email_id: uuid.UUID) -> EmailCaptureView | None: ...

    def mark_raw_captured(
        self, email_id: uuid.UUID, *, raw_object_key: str, raw_sha256: str
    ) -> None: ...


class OutboxRepositoryPort(Protocol):
    def enqueue(
        self,
        *,
        event_type: str,
        aggregate_type: str,
        aggregate_id: uuid.UUID,
        aggregate_generation: int | None,
        payload: dict[str, object],
    ) -> uuid.UUID: ...

    def list_pending(self, limit: int = 100) -> list[OutboxEvent]: ...

    def mark_published(self, event_id: uuid.UUID) -> None: ...

    def mark_failed(self, event_id: uuid.UUID, error: str) -> None: ...


class UnitOfWork(Protocol):
    # Read-only properties so concrete repositories (subtypes) satisfy the port
    # covariantly; a plain mutable attribute would be invariant.
    @property
    def emails(self) -> EmailRepositoryPort: ...

    @property
    def outbox(self) -> OutboxRepositoryPort: ...

    def commit(self) -> None: ...
