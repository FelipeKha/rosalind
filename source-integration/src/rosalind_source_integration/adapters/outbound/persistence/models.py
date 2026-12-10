"""SQLAlchemy models for the ``source`` schema in a user's database.

This schema is owned by Source Integration. It stores a synchronised
representation of provider metadata, sync state, lifecycle tombstones and the
durable outbox. It never stores parsed content; raw messages live in object
storage and derived content belongs to Content Processing (``content`` schema).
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

from rosalind_source_integration.adapters.outbound.persistence.base import (
    Base,
    utcnow,
)

SCHEMA = "source"

_CONNECTION_STATUSES = ("active", "paused", "error", "disconnected")
_EMAIL_STATUSES = ("active", "trashed", "deleted", "source_unavailable")
_CAPTURE_STATUSES = ("not_required", "pending", "captured", "failed")
_PURGE_STATUSES = ("pending", "completed", "failed")


def _in_check(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    rendered = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({rendered})", name=name)


class SourceAccount(Base):
    __tablename__ = "source_accounts"
    __table_args__ = (
        _in_check(
            "connection_status", _CONNECTION_STATUSES, "ck_source_accounts_status"
        ),
        UniqueConstraint(
            "environment_id",
            "source_type",
            "provider_account_id",
            name="uq_source_accounts_provider",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    environment_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    account_name: Mapped[str] = mapped_column(Text, nullable=False)
    endpoint_reference: Mapped[str] = mapped_column(Text, nullable=False)
    credential_secret_ref: Mapped[str] = mapped_column(Text, nullable=False)
    provider_account_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    connection_status: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class SourceSyncState(Base):
    __tablename__ = "source_sync_states"
    __table_args__ = (
        UniqueConstraint(
            "source_account_id", "object_type", name="uq_sync_state_account_type"
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source_account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{SCHEMA}.source_accounts.id", ondelete="CASCADE"),
        nullable=False,
    )
    object_type: Mapped[str] = mapped_column(Text, nullable=False)
    state_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    initial_sync_status: Mapped[str] = mapped_column(Text, nullable=False)
    initial_sync_cursor: Mapped[dict[str, object] | None] = mapped_column(
        JSONB, nullable=True
    )
    last_successful_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class Mailbox(Base):
    __tablename__ = "mailboxes"
    __table_args__ = (
        UniqueConstraint(
            "source_account_id",
            "source_mailbox_id",
            name="uq_mailboxes_account_source",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source_account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{SCHEMA}.source_accounts.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_mailbox_id: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    parent_source_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    role: Mapped[str | None] = mapped_column(Text, nullable=True)
    attributes: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    source_status: Mapped[str] = mapped_column(Text, nullable=False)
    source_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class Email(Base):
    __tablename__ = "emails"
    __table_args__ = (
        _in_check("source_status", _EMAIL_STATUSES, "ck_emails_source_status"),
        _in_check("raw_capture_status", _CAPTURE_STATUSES, "ck_emails_capture_status"),
        UniqueConstraint(
            "source_account_id", "source_email_id", name="uq_emails_account_source"
        ),
        Index("ix_emails_account_status", "source_account_id", "source_status"),
        Index("ix_emails_capture_status", "raw_capture_status"),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source_account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{SCHEMA}.source_accounts.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_email_id: Mapped[str] = mapped_column(Text, nullable=False)
    source_thread_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_blob_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    rfc_message_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_fingerprint: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_status: Mapped[str] = mapped_column(Text, nullable=False, default="active")
    source_generation: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=1
    )
    subject: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    received_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    has_attachment: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    keywords: Mapped[dict[str, bool]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    participants: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    source_metadata: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    raw_object_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_sha256: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_capture_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="not_required"
    )
    source_created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    source_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class EmailMailbox(Base):
    __tablename__ = "email_mailboxes"
    __table_args__ = ({"schema": SCHEMA},)

    email_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{SCHEMA}.emails.id", ondelete="CASCADE"), primary_key=True
    )
    mailbox_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{SCHEMA}.mailboxes.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class DeletionTombstone(Base):
    __tablename__ = "deletion_tombstones"
    __table_args__ = (
        _in_check("purge_status", _PURGE_STATUSES, "ck_tombstones_purge_status"),
        UniqueConstraint(
            "resource_id", "resource_generation", name="uq_tombstones_resource_gen"
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source_account_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    resource_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    source_object_id: Mapped[str] = mapped_column(Text, nullable=False)
    resource_generation: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    source_state_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    deleted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    purge_status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class OutboxEvent(Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        Index(
            "ix_outbox_pending",
            "created_at",
            postgresql_where=text("published_at IS NULL"),
        ),
        Index(
            "ix_outbox_dispatchable",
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
    # Dispatch scheduling / lease. A claimed row is safe to reclaim once its
    # lease expires, so a crashed dispatcher never strands an event.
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
