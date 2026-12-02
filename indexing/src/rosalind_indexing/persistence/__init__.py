"""Persistence adapter for the per-user ``indexing`` schema."""

from __future__ import annotations

from rosalind_indexing.persistence.base import Base, utcnow
from rosalind_indexing.persistence.models import (
    ActiveProfile,
    Chunk,
    ChunkingProfile,
    Embedding,
    EmbeddingProfile,
    IndexingOutboxEvent,
    IndexingRun,
    ResourceIndexState,
)
from rosalind_indexing.persistence.repositories import (
    ContentReaderRepository,
    IndexingUnitOfWork,
    OutboxRepository,
    ReconcileRepository,
    verify_read_contracts,
)
from rosalind_indexing.persistence.session import create_session_factory

__all__ = [
    "ActiveProfile",
    "Base",
    "Chunk",
    "ChunkingProfile",
    "ContentReaderRepository",
    "Embedding",
    "EmbeddingProfile",
    "IndexingOutboxEvent",
    "IndexingRun",
    "IndexingUnitOfWork",
    "OutboxRepository",
    "ReconcileRepository",
    "ResourceIndexState",
    "create_session_factory",
    "utcnow",
    "verify_read_contracts",
]
