"""Persistence ports for the content-processing use case."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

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


class ContentUnitOfWork(Protocol):
    @property
    def email_context(self) -> EmailContextPort: ...

    @property
    def profiles(self) -> ProfilePort: ...

    @property
    def extractions(self) -> ExtractionPort: ...

    @property
    def outbox(self) -> OutboxPort: ...

    def commit(self) -> None: ...
