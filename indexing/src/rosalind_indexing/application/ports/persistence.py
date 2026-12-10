"""Persistence ports for the indexing use cases.

The application layer works with profiles, chunk drafts, guarded embedding
writes and run state; concrete SQLAlchemy repositories implement these.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from rosalind_indexing.application.ports.content import ContentReader
from rosalind_indexing.domain.chunks import ChunkDraft
from rosalind_indexing.domain.embedding import EmbeddingSpace, Vector


@dataclass(frozen=True, slots=True)
class ChunkingProfileSpec:
    name: str
    version: str
    resource_type: str
    configuration: Mapping[str, object]
    configuration_hash: str


@dataclass(frozen=True, slots=True)
class EmbeddingProfileSpec:
    name: str
    space: EmbeddingSpace
    tokenizer_revision: str = ""


@dataclass(frozen=True, slots=True)
class RunState:
    id: uuid.UUID
    status: str


@dataclass(frozen=True, slots=True)
class EmbeddingWrite:
    chunk_id: uuid.UUID
    vector: Vector
    text_sha256: str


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


@dataclass(frozen=True, slots=True)
class ReconcileSummary:
    missing_runs: int = 0
    empty_runs: int = 0
    residual_chunks: int = 0


class ProfileRepository(Protocol):
    def get_or_create_chunking(self, spec: ChunkingProfileSpec) -> uuid.UUID: ...

    def get_or_create_embedding(self, spec: EmbeddingProfileSpec) -> uuid.UUID: ...

    def ensure_active(
        self,
        *,
        resource_type: str,
        chunking_profile_id: uuid.UUID,
        embedding_profile_id: uuid.UUID,
    ) -> None: ...

    def set_active(
        self,
        *,
        resource_type: str,
        chunking_profile_id: uuid.UUID,
        embedding_profile_id: uuid.UUID,
    ) -> None: ...


class ChunkRepository(Protocol):
    def replace_for_content(
        self,
        *,
        content_id: uuid.UUID,
        chunking_profile_id: uuid.UUID,
        drafts: Sequence[ChunkDraft],
    ) -> int: ...

    def delete_for_resource(self, resource_id: uuid.UUID) -> int: ...


class EmbeddingRepository(Protocol):
    def upsert_many(
        self,
        *,
        embedding_profile_id: uuid.UUID,
        writes: Sequence[EmbeddingWrite],
    ) -> int: ...


class RunRepository(Protocol):
    def get_or_create(
        self,
        *,
        resource_id: uuid.UUID,
        content_id: uuid.UUID,
        source_generation: int,
        chunk_kind: str,
        attachment_id: uuid.UUID | None,
        chunking_profile_id: uuid.UUID,
        embedding_profile_id: uuid.UUID,
    ) -> RunState: ...

    def complete(self, run_id: uuid.UUID, *, chunk_count: int) -> None: ...

    def fail(
        self, run_id: uuid.UUID, *, error_code: str, error_message: str
    ) -> None: ...

    def mark_deleted(self, resource_id: uuid.UUID) -> int: ...


class ResourceStateRepository(Protocol):
    def current(self, resource_id: uuid.UUID) -> tuple[int, str] | None: ...

    def is_current(self, *, resource_id: uuid.UUID, source_generation: int) -> bool: ...

    def mark_active(
        self,
        *,
        resource_id: uuid.UUID,
        source_generation: int,
        content_id: uuid.UUID,
    ) -> None: ...

    def mark_unavailable(
        self, *, resource_id: uuid.UUID, source_generation: int
    ) -> None: ...


class ReconcileRepository(Protocol):
    def summary(
        self,
        *,
        chunking_profile_id: uuid.UUID,
        embedding_profile_id: uuid.UUID,
    ) -> ReconcileSummary: ...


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


class IndexingUnitOfWork(Protocol):
    @property
    def content(self) -> ContentReader: ...

    @property
    def profiles(self) -> ProfileRepository: ...

    @property
    def chunks(self) -> ChunkRepository: ...

    @property
    def embeddings(self) -> EmbeddingRepository: ...

    @property
    def runs(self) -> RunRepository: ...

    @property
    def state(self) -> ResourceStateRepository: ...

    @property
    def outbox(self) -> OutboxPort: ...

    @property
    def reconcile(self) -> ReconcileRepository: ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...
