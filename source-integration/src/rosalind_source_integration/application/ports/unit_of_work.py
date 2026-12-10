"""Narrow persistence ports for source use cases.

The concrete unit of work in ``adapters.outbound.persistence`` satisfies these
protocols structurally, so application services never import adapter code.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from rosalind_source_integration.domain import OutboxEvent, SourceEmail, SourceMailbox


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


@dataclass(frozen=True, slots=True)
class EmailUpsertResult:
    id: uuid.UUID
    source_generation: int
    created: bool


@dataclass(frozen=True, slots=True)
class SyncStateView:
    state_token: str | None
    initial_sync_status: str


class EmailRepositoryPort(Protocol):
    def get_capture_view(self, email_id: uuid.UUID) -> EmailCaptureView | None: ...

    def mark_raw_captured(
        self, email_id: uuid.UUID, *, raw_object_key: str, raw_sha256: str
    ) -> None: ...

    def mark_capture_failed(self, email_id: uuid.UUID, error: str) -> None: ...

    def list_pending_capture(
        self, source_account_id: uuid.UUID, limit: int = 100
    ) -> list[EmailCaptureView]: ...

    def upsert_envelope(
        self,
        source_account_id: uuid.UUID,
        email: SourceEmail,
        *,
        content_fingerprint: str | None = None,
    ) -> EmailUpsertResult: ...

    def internal_id_for(
        self, source_account_id: uuid.UUID, source_email_id: str
    ) -> uuid.UUID | None: ...

    def replace_mailboxes(
        self, email_id: uuid.UUID, mailbox_ids: list[uuid.UUID]
    ) -> None: ...

    def mark_destroyed(self, email_id: uuid.UUID, *, reason: str) -> int: ...


class MailboxRepositoryPort(Protocol):
    def upsert_many(
        self, source_account_id: uuid.UUID, mailboxes: list[SourceMailbox]
    ) -> dict[str, uuid.UUID]: ...

    def by_source_ids(
        self, source_account_id: uuid.UUID, own_ids: set[str]
    ) -> dict[str, uuid.UUID]: ...


class SyncStateRepositoryPort(Protocol):
    def get(
        self, source_account_id: uuid.UUID, object_type: str
    ) -> SyncStateView | None: ...

    def upsert(
        self,
        *,
        source_account_id: uuid.UUID,
        object_type: str,
        state_token: str | None = None,
        initial_sync_status: str | None = None,
        initial_sync_cursor: dict[str, object] | None = None,
        last_successful_sync_at: datetime | None = None,
        last_error_code: str | None = None,
    ) -> SyncStateView: ...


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

    def claim_batch(
        self,
        *,
        worker_id: str,
        limit: int = 100,
        lease_seconds: float = 120.0,
        now: datetime | None = None,
    ) -> list[OutboxEvent]: ...

    def list_pending(self, limit: int = 100) -> list[OutboxEvent]: ...

    def mark_published(self, event_id: uuid.UUID) -> None: ...

    def release(
        self,
        event_id: uuid.UUID,
        *,
        error_code: str,
        error: str,
        retry_at: datetime,
    ) -> None: ...

    def quarantine(
        self,
        event_id: uuid.UUID,
        *,
        error_code: str,
        error: str,
    ) -> None: ...


class UnitOfWork(Protocol):
    # Read-only properties so concrete repositories (subtypes) satisfy the port
    # covariantly; a plain mutable attribute would be invariant.
    @property
    def emails(self) -> EmailRepositoryPort: ...

    @property
    def mailboxes(self) -> MailboxRepositoryPort: ...

    @property
    def sync_states(self) -> SyncStateRepositoryPort: ...

    @property
    def outbox(self) -> OutboxRepositoryPort: ...

    def commit(self) -> None: ...
