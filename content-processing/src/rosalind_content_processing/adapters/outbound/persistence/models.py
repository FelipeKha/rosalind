"""SQLAlchemy models for the per-user ``content`` schema.

Content Processing owns these tables. They hold derived, rebuildable content
(text, attachment metadata, run state, outbox). No cross-service foreign keys
to ``source.emails``; that reference is validated at the application layer.
"""

from __future__ import annotations

import uuid
from datetime import datetime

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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from rosalind_content_processing.adapters.outbound.persistence.base import (
    Base,
    utcnow,
)

SCHEMA = "content"

_CONTENT_KINDS = (
    "email_body",
    "attachment_text",
    "inline_resource_metadata",
    "nested_email",
)
_RUN_STATUSES = (
    "pending",
    "processing",
    "completed",
    "partial",
    "retryable_failure",
    "failed",
    "cancelled",
    "stale",
    "deleted",
)
_ATTACHMENT_STATUSES = (
    "pending",
    "done",
    "empty",
    "needs_ocr",
    "unsupported",
    "too_large",
    "encrypted",
    "failed",
    "rejected_limit",
)
_PURGE_STATUSES = ("pending", "completed", "failed")


def _in_check(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    rendered = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({rendered})", name=name)


class ProcessingProfile(Base):
    __tablename__ = "processing_profiles"
    __table_args__ = ({"schema": SCHEMA},)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    fingerprint: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    parser_name: Mapped[str] = mapped_column(Text, nullable=False)
    parser_version: Mapped[str] = mapped_column(Text, nullable=False)
    html_normaliser_version: Mapped[str] = mapped_column(Text, nullable=False)
    body_selection_version: Mapped[str] = mapped_column(Text, nullable=False)
    attachment_extractor_versions: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    limits: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ExtractionRun(Base):
    __tablename__ = "extraction_runs"
    __table_args__ = (
        _in_check("status", _RUN_STATUSES, "ck_extraction_runs_status"),
        UniqueConstraint(
            "resource_id",
            "source_generation",
            "processing_profile_id",
            name="uq_extraction_run_resource_generation_profile",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    resource_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    source_account_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    source_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)
    processing_profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{SCHEMA}.processing_profiles.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error_category: Mapped[str | None] = mapped_column(Text, nullable=True)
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


class Attachment(Base):
    __tablename__ = "attachments"
    __table_args__ = (
        _in_check(
            "extraction_status",
            _ATTACHMENT_STATUSES,
            "ck_attachments_extraction_status",
        ),
        UniqueConstraint(
            "resource_id",
            "source_generation",
            "part_id",
            name="uq_attachments_resource_generation_part",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    resource_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    source_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)
    part_id: Mapped[str] = mapped_column(Text, nullable=False)
    part_index: Mapped[int] = mapped_column(Integer, nullable=False)
    filename: Mapped[str | None] = mapped_column(Text, nullable=True)
    declared_mime: Mapped[str | None] = mapped_column(Text, nullable=True)
    detected_mime: Mapped[str | None] = mapped_column(Text, nullable=True)
    disposition: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    extraction_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pending"
    )
    extractor_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    extractor_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class ExtractedContent(Base):
    __tablename__ = "extracted_contents"
    __table_args__ = (
        _in_check("content_kind", _CONTENT_KINDS, "ck_extracted_contents_kind"),
        Index(
            "uq_extracted_body",
            "resource_id",
            "source_generation",
            "content_kind",
            "processing_profile_id",
            unique=True,
            postgresql_where=text("attachment_id IS NULL"),
        ),
        Index(
            "uq_extracted_attachment",
            "resource_id",
            "source_generation",
            "content_kind",
            "processing_profile_id",
            "attachment_id",
            unique=True,
            postgresql_where=text("attachment_id IS NOT NULL"),
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    extraction_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{SCHEMA}.extraction_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    resource_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    source_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)
    processing_profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{SCHEMA}.processing_profiles.id"), nullable=False
    )
    content_kind: Mapped[str] = mapped_column(Text, nullable=False)
    attachment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(f"{SCHEMA}.attachments.id", ondelete="CASCADE"), nullable=True
    )
    original_content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    extracted_content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    normalised_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_html: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ExtractionError(Base):
    __tablename__ = "extraction_errors"
    __table_args__ = ({"schema": SCHEMA},)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    extraction_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{SCHEMA}.extraction_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    attachment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(f"{SCHEMA}.attachments.id", ondelete="CASCADE"), nullable=True
    )
    category: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    terminal: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ContentOutboxEvent(Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        Index(
            "ix_content_outbox_pending",
            "created_at",
            postgresql_where=text("published_at IS NULL"),
        ),
        Index(
            "ix_content_outbox_dispatchable",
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


class PurgeState(Base):
    __tablename__ = "purge_state"
    __table_args__ = (
        _in_check("status", _PURGE_STATUSES, "ck_purge_state_status"),
        UniqueConstraint(
            "resource_id", "source_generation", name="uq_purge_resource_generation"
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    resource_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    source_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
