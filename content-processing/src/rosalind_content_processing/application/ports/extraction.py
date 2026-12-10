"""Persistence ports for the content-processing use case."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from rosalind_content_processing.domain.mime import ParsedAttachment
from rosalind_content_processing.domain.profile import ProcessingProfileSpec


@dataclass(frozen=True, slots=True)
class EmailContext:
    """Read-only view of the source-owned email needed for processing."""

    resource_id: uuid.UUID
    source_account_id: uuid.UUID
    source_generation: int
    source_status: str
    raw_object_key: str | None
    raw_sha256: str | None
    raw_capture_status: str


@dataclass(frozen=True, slots=True)
class RunState:
    id: uuid.UUID
    status: str


class EmailContextPort(Protocol):
    def get(self, resource_id: uuid.UUID) -> EmailContext | None: ...


class ProfilePort(Protocol):
    def get_or_create(self, spec: ProcessingProfileSpec) -> uuid.UUID: ...

    def get_by_fingerprint(self, fingerprint: str) -> uuid.UUID | None: ...


class ExtractionPort(Protocol):
    def get_or_create_run(
        self,
        *,
        resource_id: uuid.UUID,
        source_account_id: uuid.UUID,
        source_generation: int,
        processing_profile_id: uuid.UUID,
    ) -> RunState: ...

    def complete_run(self, run_id: uuid.UUID, *, status: str) -> None: ...

    def upsert_body(
        self,
        *,
        run_id: uuid.UUID,
        resource_id: uuid.UUID,
        source_generation: int,
        processing_profile_id: uuid.UUID,
        original_content_hash: str,
        extracted_content_hash: str,
        raw_text: str | None,
        normalised_text: str | None,
        original_html: str | None,
    ) -> uuid.UUID: ...

    def add_diagnostic(
        self,
        *,
        run_id: uuid.UUID,
        category: str,
        detail: str | None,
        terminal: bool,
    ) -> None: ...

    def upsert_attachment(
        self,
        *,
        resource_id: uuid.UUID,
        source_generation: int,
        part: ParsedAttachment,
    ) -> uuid.UUID: ...

    def set_attachment_result(
        self,
        attachment_id: uuid.UUID,
        *,
        status: str,
        extractor_name: str | None,
        extractor_version: str | None,
        error: str | None,
        page_count: int | None,
        truncated: bool,
    ) -> None: ...

    def upsert_attachment_content(
        self,
        *,
        run_id: uuid.UUID,
        attachment_id: uuid.UUID,
        resource_id: uuid.UUID,
        source_generation: int,
        processing_profile_id: uuid.UUID,
        original_content_hash: str,
        extracted_content_hash: str,
        raw_text: str | None,
        normalised_text: str | None,
    ) -> uuid.UUID: ...

    def list_resources_for_profile(
        self, processing_profile_id: uuid.UUID
    ) -> list[tuple[uuid.UUID, int]]: ...


@dataclass(frozen=True, slots=True)
class OutboxRecord:
    id: uuid.UUID
    event_type: str
    aggregate_type: str
    aggregate_id: uuid.UUID
    aggregate_generation: int | None
    payload: dict[str, object]
    created_at: datetime
    published_at: datetime | None
    attempt_count: int
    last_error: str | None


class OutboxPort(Protocol):
    def enqueue(
        self,
        *,
        event_type: str,
        aggregate_type: str,
        aggregate_id: uuid.UUID,
        aggregate_generation: int | None,
        payload: dict[str, object],
    ) -> uuid.UUID: ...

    def list_pending(self, limit: int = 100) -> list[OutboxRecord]: ...

    def claim_batch(
        self,
        *,
        worker_id: str,
        limit: int = 100,
        lease_seconds: float = 120.0,
        now: datetime | None = None,
    ) -> list[OutboxRecord]: ...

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


class PurgePort(Protocol):
    def purge_resource(
        self,
        *,
        resource_id: uuid.UUID,
        source_generation: int,
        reason: str,
    ) -> None: ...


class ContentUnitOfWork(Protocol):
    @property
    def email_context(self) -> EmailContextPort: ...

    @property
    def profiles(self) -> ProfilePort: ...

    @property
    def extractions(self) -> ExtractionPort: ...

    @property
    def outbox(self) -> OutboxPort: ...

    @property
    def purge(self) -> PurgePort: ...

    def commit(self) -> None: ...
