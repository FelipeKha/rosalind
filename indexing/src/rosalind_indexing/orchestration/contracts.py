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
