"""Workflow/activity contracts (identifiers and hashes only)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class IndexContentInput:
    environment_id: uuid.UUID
    resource_id: uuid.UUID
    content_id: uuid.UUID
    source_generation: int
    content_hash: str
    content_kind: str
    attachment_id: uuid.UUID | None


@dataclass(frozen=True, slots=True)
class IndexContentOutcome:
    status: str
    chunk_count: int = 0
    chunking_profile_id: uuid.UUID | None = None
    embedding_profile_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class DeleteIndexedResourceInput:
    environment_id: uuid.UUID
    resource_id: uuid.UUID
    source_generation: int
    reason: str


@dataclass(frozen=True, slots=True)
class DeleteIndexedResourceOutcome:
    status: str
    deleted_chunks: int = 0


@dataclass(frozen=True, slots=True)
class DispatchOutboxInput:
    environment_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class ReindexCandidate:
    resource_id: uuid.UUID
    content_id: uuid.UUID
    source_generation: int
    content_hash: str
    content_kind: str
    attachment_id: uuid.UUID | None


@dataclass(frozen=True, slots=True)
class ListReindexCandidatesInput:
    environment_id: uuid.UUID
    after: uuid.UUID | None
    limit: int


@dataclass(frozen=True, slots=True)
class ReindexCandidateBatch:
    items: tuple[ReindexCandidate, ...]
    next_cursor: uuid.UUID | None


@dataclass(frozen=True, slots=True)
class ReindexOutcome:
    processed: int
    indexed: int
    skipped: int


@dataclass(frozen=True, slots=True)
class ActivateProfilesInput:
    environment_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class ActivateProfilesOutcome:
    chunking_profile_id: uuid.UUID
    embedding_profile_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class ReprocessOutcome:
    processed: int
    indexed: int
    skipped: int
    activated: bool
    chunking_profile_id: uuid.UUID | None = None
    embedding_profile_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class ReconcileInput:
    environment_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class ReconcileOutcome:
    missing_runs: int
    empty_runs: int
    residual_chunks: int
