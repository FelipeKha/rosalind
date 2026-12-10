"""SQLAlchemy models for the per-user ``indexing`` schema.

Indexing owns chunks, embeddings, profiles, run state and index availability.
It reads source/content rows through column contracts; there are no
cross-schema foreign keys. All rows are derived and rebuildable.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pgvector.sqlalchemy.halfvec import HALFVEC
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from rosalind_indexing.persistence.base import Base, utcnow

SCHEMA = "indexing"

_CHUNK_KINDS = ("email_body", "email_quote", "attachment")
_DIRECTIONS = ("received", "sent", "self", "unknown")
_RUN_STATUSES = (
    "pending",
    "processing",
    "completed",
    "failed",
    "stale",
    "deleted",
)
_PROFILE_STATUSES = ("active", "candidate", "retired")


def _in_check(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    rendered = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({rendered})", name=name)


class ChunkingProfile(Base):
    __tablename__ = "chunking_profiles"
    __table_args__ = (
        UniqueConstraint("configuration_hash"),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(Text, nullable=False)
    resource_type: Mapped[str] = mapped_column(Text, nullable=False)
    configuration: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    configuration_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class EmbeddingProfile(Base):
    __tablename__ = "embedding_profiles"
    __table_args__ = (
        _in_check("status", _PROFILE_STATUSES, "ck_embedding_profiles_status"),
        UniqueConstraint("name", "model_revision"),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    model_name: Mapped[str] = mapped_column(Text, nullable=False)
    model_revision: Mapped[str] = mapped_column(Text, nullable=False)
    tokenizer_revision: Mapped[str] = mapped_column(Text, nullable=False)
    dimensions: Mapped[int] = mapped_column(Integer, nullable=False)
    dtype: Mapped[str] = mapped_column(Text, nullable=False)
    distance_metric: Mapped[str] = mapped_column(Text, nullable=False)
    normalization: Mapped[str] = mapped_column(Text, nullable=False)
    configuration: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class Chunk(Base):
    __tablename__ = "chunks"
    __table_args__ = (
        _in_check("chunk_kind", _CHUNK_KINDS, "ck_chunks_kind"),
        _in_check("direction", _DIRECTIONS, "ck_chunks_direction"),
        UniqueConstraint(
            "content_id",
            "chunking_profile_id",
            "seq",
            name="uq_chunks_content_profile_seq",
        ),
        Index("ix_chunks_resource_generation", "resource_id", "source_generation"),
        Index("ix_chunks_content_profile", "content_id", "chunking_profile_id"),
        Index("ix_chunks_scope_time", "source_account_id", "sent_at"),
        Index("ix_chunks_sender", "sender_handle"),
        Index("ix_chunks_recipients", "recipient_handles", postgresql_using="gin"),
        Index("ix_chunks_participants", "participant_handles", postgresql_using="gin"),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    resource_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    resource_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_account_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    content_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    source_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)
    chunk_kind: Mapped[str] = mapped_column(Text, nullable=False)
    attachment_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    chunking_profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{SCHEMA}.chunking_profiles.id"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    text_for_index: Mapped[str] = mapped_column(Text, nullable=False)
    text_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)
    language: Mapped[str | None] = mapped_column(Text, nullable=True)
    provenance: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    sender_handle: Mapped[str] = mapped_column(Text, nullable=False, default="")
    recipient_handles: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list
    )
    participant_handles: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list
    )
    direction: Mapped[str] = mapped_column(Text, nullable=False, default="unknown")
    has_attachment: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_trash_or_spam: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class Embedding(Base):
    __tablename__ = "embeddings"
    __table_args__ = (
        UniqueConstraint(
            "chunk_id", "embedding_profile_id", name="uq_embeddings_chunk_profile"
        ),
        Index("ix_embeddings_profile_chunk", "embedding_profile_id", "chunk_id"),
        Index(
            "ix_embeddings_hnsw",
            "vector",
            postgresql_using="hnsw",
            postgresql_ops={"vector": "halfvec_cosine_ops"},
            postgresql_with={"m": 16, "ef_construction": 64},
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    chunk_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{SCHEMA}.chunks.id", ondelete="CASCADE"), nullable=False
    )
    embedding_profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{SCHEMA}.embedding_profiles.id"), nullable=False
    )
    vector: Mapped[list[float]] = mapped_column(HALFVEC(1024), nullable=False)
    text_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ResourceIndexState(Base):
    __tablename__ = "resource_index_state"
    __table_args__ = ({"schema": SCHEMA},)

    resource_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    current_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)
    current_content_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    availability_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class IndexingRun(Base):
    __tablename__ = "indexing_runs"
    __table_args__ = (
        _in_check("status", _RUN_STATUSES, "ck_indexing_runs_status"),
        UniqueConstraint(
            "resource_id",
            "content_id",
            "chunking_profile_id",
            "embedding_profile_id",
            name="uq_runs_resource_content_profiles",
        ),
        Index("ix_runs_resource", "resource_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    resource_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    content_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    source_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)
    chunk_kind: Mapped[str] = mapped_column(Text, nullable=False)
    attachment_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    chunking_profile_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    embedding_profile_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class ActiveProfile(Base):
    __tablename__ = "active_profiles"
    __table_args__ = ({"schema": SCHEMA},)

    resource_type: Mapped[str] = mapped_column(Text, primary_key=True)
    chunking_profile_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    embedding_profile_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class IndexingOutboxEvent(Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        Index(
            "ix_indexing_outbox_pending",
            "created_at",
            postgresql_where=text("published_at IS NULL"),
        ),
        Index(
            "ix_indexing_outbox_dispatchable",
            "next_attempt_at",
            postgresql_where=text("published_at IS NULL AND terminal_at IS NULL"),
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    aggregate_type: Mapped[str] = mapped_column(Text, nullable=False)
    aggregate_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    aggregate_generation: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    payload: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    locked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    locked_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    terminal_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
