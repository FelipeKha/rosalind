"""Repositories for the ``source`` schema.

Repositories translate between the source-neutral domain entities and the
``source`` tables. They perform no network I/O and no MIME parsing; the caller
owns the transaction through the unit of work.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from rosalind_source_integration.adapters.outbound.persistence import models
from rosalind_source_integration.adapters.outbound.persistence.base import utcnow
from rosalind_source_integration.application.ports.unit_of_work import (
    EmailCaptureView,
    EmailUpsertResult,
    SyncStateView,
)
from rosalind_source_integration.domain import OutboxEvent, SourceEmail, SourceMailbox

_MAX_ERROR_CHARS = 500


class SourceAccountRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(
        self,
        *,
        environment_id: uuid.UUID,
        source_type: str,
        account_name: str,
        endpoint_reference: str,
        credential_secret_ref: str,
        provider_account_id: str | None = None,
        connection_status: str = "active",
    ) -> models.SourceAccount:
        account = models.SourceAccount(
            environment_id=environment_id,
            source_type=source_type,
            account_name=account_name,
            endpoint_reference=endpoint_reference,
            credential_secret_ref=credential_secret_ref,
            provider_account_id=provider_account_id,
            connection_status=connection_status,
        )
        self._session.add(account)
        self._session.flush()
        return account

    def get(self, account_id: uuid.UUID) -> models.SourceAccount | None:
        return self._session.get(models.SourceAccount, account_id)

    def get_by_provider(
        self,
        *,
        environment_id: uuid.UUID,
        source_type: str,
        provider_account_id: str,
    ) -> models.SourceAccount | None:
        statement = select(models.SourceAccount).where(
            models.SourceAccount.environment_id == environment_id,
            models.SourceAccount.source_type == source_type,
            models.SourceAccount.provider_account_id == provider_account_id,
        )
        return self._session.scalars(statement).first()


class SyncStateRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def _get_model(
        self, source_account_id: uuid.UUID, object_type: str
    ) -> models.SourceSyncState | None:
        statement = select(models.SourceSyncState).where(
            models.SourceSyncState.source_account_id == source_account_id,
            models.SourceSyncState.object_type == object_type,
        )
        return self._session.scalars(statement).first()

    def get(
        self, source_account_id: uuid.UUID, object_type: str
    ) -> SyncStateView | None:
        row = self._get_model(source_account_id, object_type)
        if row is None:
            return None
        return SyncStateView(
            state_token=row.state_token,
            initial_sync_status=row.initial_sync_status,
        )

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
    ) -> SyncStateView:
        row = self._get_model(source_account_id, object_type)
        if row is None:
            row = models.SourceSyncState(
                source_account_id=source_account_id,
                object_type=object_type,
                initial_sync_status=initial_sync_status or "pending",
            )
            self._session.add(row)
        if state_token is not None:
            row.state_token = state_token
        if initial_sync_status is not None:
            row.initial_sync_status = initial_sync_status
        if initial_sync_cursor is not None:
            row.initial_sync_cursor = initial_sync_cursor
        if last_successful_sync_at is not None:
            row.last_successful_sync_at = last_successful_sync_at
        if last_error_code is not None:
            row.last_error_code = last_error_code
        self._session.flush()
        return SyncStateView(
            state_token=row.state_token,
            initial_sync_status=row.initial_sync_status,
        )


class MailboxRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def upsert_many(
        self, source_account_id: uuid.UUID, mailboxes: list[SourceMailbox]
    ) -> dict[str, uuid.UUID]:
        existing = {
            row.source_mailbox_id: row
            for row in self._session.scalars(
                select(models.Mailbox).where(
                    models.Mailbox.source_account_id == source_account_id
                )
            ).all()
        }
        ordered: list[tuple[str, models.Mailbox]] = []
        for mailbox in mailboxes:
            row = existing.get(mailbox.source_object_id)
            if row is None:
                row = models.Mailbox(
                    source_account_id=source_account_id,
                    source_mailbox_id=mailbox.source_object_id,
                    name=mailbox.name,
                    source_status="active",
                )
                self._session.add(row)
            row.name = mailbox.name
            row.parent_source_id = mailbox.parent_source_id
            row.role = mailbox.role
            row.attributes = dict(mailbox.attributes)
            ordered.append((mailbox.source_object_id, row))
        self._session.flush()
        return {source_id: row.id for source_id, row in ordered}

    def by_source_ids(
        self, source_account_id: uuid.UUID, own_ids: set[str]
    ) -> dict[str, uuid.UUID]:
        if not own_ids:
            return {}
        rows = self._session.scalars(
            select(models.Mailbox).where(
                models.Mailbox.source_account_id == source_account_id,
                models.Mailbox.source_mailbox_id.in_(own_ids),
            )
        ).all()
        return {row.source_mailbox_id: row.id for row in rows}


class EmailRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def upsert_envelope(
        self,
        source_account_id: uuid.UUID,
        email: SourceEmail,
        *,
        content_fingerprint: str | None = None,
    ) -> EmailUpsertResult:
        row = self.get_by_source_id(source_account_id, email.source_object_id)
        created = row is None
        content_changed = created or (
            content_fingerprint is not None
            and row is not None
            and row.source_fingerprint != content_fingerprint
        )
        if row is None:
            row = models.Email(
                source_account_id=source_account_id,
                source_email_id=email.source_object_id,
                source_generation=1,
                source_status="active",
                raw_capture_status="not_required",
                keywords={},
                participants=[],
                source_metadata={},
                has_attachment=False,
            )
            self._session.add(row)
        row.source_thread_id = email.source_thread_id
        row.source_blob_id = email.blob_id
        row.rfc_message_id = email.rfc_message_id
        row.subject = email.subject
        row.sent_at = email.sent_at
        row.received_at = email.received_at
        row.size_bytes = email.size
        row.has_attachment = email.has_attachment
        row.keywords = dict(email.keywords)
        row.participants = _participants(email)
        if content_fingerprint is not None:
            if (
                row.source_fingerprint is not None
                and row.source_fingerprint != content_fingerprint
            ):
                row.source_generation += 1
            row.source_fingerprint = content_fingerprint
        if content_changed and email.blob_id is not None:
            row.raw_capture_status = "pending"
        self._session.flush()
        return EmailUpsertResult(
            id=row.id,
            source_generation=row.source_generation,
            created=created,
        )

    def get(self, email_id: uuid.UUID) -> models.Email | None:
        return self._session.get(models.Email, email_id)

    def internal_id_for(
        self, source_account_id: uuid.UUID, source_email_id: str
    ) -> uuid.UUID | None:
        row = self.get_by_source_id(source_account_id, source_email_id)
        return None if row is None else row.id

    def get_capture_view(self, email_id: uuid.UUID) -> EmailCaptureView | None:
        row = self._session.get(models.Email, email_id)
        return None if row is None else _capture_view(row)

    def list_pending_capture(
        self, source_account_id: uuid.UUID, limit: int = 100
    ) -> list[EmailCaptureView]:
        rows = self._session.scalars(
            select(models.Email)
            .where(
                models.Email.source_account_id == source_account_id,
                models.Email.raw_capture_status == "pending",
                models.Email.source_status == "active",
                models.Email.source_blob_id.is_not(None),
            )
            .order_by(models.Email.created_at)
            .limit(limit)
        ).all()
        return [_capture_view(row) for row in rows]

    def mark_capture_failed(self, email_id: uuid.UUID, error: str) -> None:
        row = self._require(email_id)
        row.raw_capture_status = "failed"
        row.source_metadata = {**row.source_metadata, "capture_error": error}
        self._session.flush()

    def get_by_source_id(
        self, source_account_id: uuid.UUID, source_email_id: str
    ) -> models.Email | None:
        statement = select(models.Email).where(
            models.Email.source_account_id == source_account_id,
            models.Email.source_email_id == source_email_id,
        )
        return self._session.scalars(statement).first()

    def replace_mailboxes(
        self, email_id: uuid.UUID, mailbox_ids: list[uuid.UUID]
    ) -> None:
        self._session.execute(
            delete(models.EmailMailbox).where(models.EmailMailbox.email_id == email_id)
        )
        for mailbox_id in dict.fromkeys(mailbox_ids):
            self._session.add(
                models.EmailMailbox(email_id=email_id, mailbox_id=mailbox_id)
            )
        self._session.flush()

    def mark_raw_captured(
        self, email_id: uuid.UUID, *, raw_object_key: str, raw_sha256: str
    ) -> None:
        row = self._require(email_id)
        row.raw_object_key = raw_object_key
        row.raw_sha256 = raw_sha256
        row.raw_capture_status = "captured"
        self._session.flush()

    def mark_destroyed(self, email_id: uuid.UUID, *, reason: str) -> int:
        row = self._require(email_id)
        now = utcnow()
        row.source_status = "deleted"
        row.deleted_at = now
        row.source_generation += 1
        self._session.add(
            models.DeletionTombstone(
                source_account_id=row.source_account_id,
                resource_id=row.id,
                source_object_id=row.source_email_id,
                resource_generation=row.source_generation,
                reason=reason,
                deleted_at=now,
            )
        )
        self._session.flush()
        return row.source_generation

    def _require(self, email_id: uuid.UUID) -> models.Email:
        row = self._session.get(models.Email, email_id)
        if row is None:
            raise LookupError(f"email {email_id} not found")
        return row


class OutboxRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def enqueue(
        self,
        *,
        event_type: str,
        aggregate_type: str,
        aggregate_id: uuid.UUID,
        aggregate_generation: int | None,
        payload: dict[str, object],
    ) -> uuid.UUID:
        row = models.OutboxEvent(
            event_type=event_type,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            aggregate_generation=aggregate_generation,
            payload=payload,
        )
        self._session.add(row)
        self._session.flush()
        return row.id

    def claim_batch(
        self,
        *,
        worker_id: str,
        limit: int = 100,
        lease_seconds: float = 120.0,
        now: datetime | None = None,
    ) -> list[OutboxEvent]:
        """Claim due, unclaimed rows for dispatch using ``SKIP LOCKED``.

        Rows are locked until the caller commits, so concurrent dispatchers
        cannot claim the same event. The lease bounds recovery if a dispatcher
        crashes mid-dispatch.
        """
        now = now or utcnow()
        lease_until = now + timedelta(seconds=lease_seconds)
        rows = self._session.scalars(
            select(models.OutboxEvent)
            .where(
                models.OutboxEvent.published_at.is_(None),
                models.OutboxEvent.terminal_at.is_(None),
                models.OutboxEvent.next_attempt_at <= now,
                or_(
                    models.OutboxEvent.lease_expires_at.is_(None),
                    models.OutboxEvent.lease_expires_at < now,
                ),
            )
            .order_by(
                models.OutboxEvent.next_attempt_at,
                models.OutboxEvent.created_at,
            )
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).all()
        for row in rows:
            row.locked_at = now
            row.locked_by = worker_id
            row.lease_expires_at = lease_until
        self._session.flush()
        return [_outbox_event(row) for row in rows]

    def list_pending(self, limit: int = 100) -> list[OutboxEvent]:
        """Read dispatchable events without claiming them (observability/tests)."""
        rows = self._session.scalars(
            select(models.OutboxEvent)
            .where(
                models.OutboxEvent.published_at.is_(None),
                models.OutboxEvent.terminal_at.is_(None),
            )
            .order_by(
                models.OutboxEvent.next_attempt_at,
                models.OutboxEvent.created_at,
            )
            .limit(limit)
        ).all()
        return [_outbox_event(row) for row in rows]

    def mark_published(self, event_id: uuid.UUID) -> None:
        row = self._require(event_id)
        row.published_at = utcnow()
        row.locked_at = None
        row.locked_by = None
        row.lease_expires_at = None
        row.last_error_code = None
        self._session.flush()

    def release(
        self,
        event_id: uuid.UUID,
        *,
        error_code: str,
        error: str,
        retry_at: datetime,
    ) -> None:
        """Record a retryable failure and make the row due again at ``retry_at``."""
        row = self._require(event_id)
        row.attempt_count += 1
        row.last_error = error[:_MAX_ERROR_CHARS]
        row.last_error_code = error_code
        row.next_attempt_at = retry_at
        row.locked_at = None
        row.locked_by = None
        row.lease_expires_at = None
        self._session.flush()

    def quarantine(
        self,
        event_id: uuid.UUID,
        *,
        error_code: str,
        error: str,
    ) -> None:
        """Mark a non-retryable failure terminal so it stops being dispatched."""
        row = self._require(event_id)
        row.attempt_count += 1
        row.last_error = error[:_MAX_ERROR_CHARS]
        row.last_error_code = error_code
        row.terminal_at = utcnow()
        row.locked_at = None
        row.locked_by = None
        row.lease_expires_at = None
        self._session.flush()

    def _require(self, event_id: uuid.UUID) -> models.OutboxEvent:
        row = self._session.get(models.OutboxEvent, event_id)
        if row is None:
            raise LookupError(f"outbox event {event_id} not found")
        return row


def _outbox_event(row: models.OutboxEvent) -> OutboxEvent:
    return OutboxEvent(
        id=row.id,
        event_type=row.event_type,
        aggregate_type=row.aggregate_type,
        aggregate_id=row.aggregate_id,
        aggregate_generation=row.aggregate_generation,
        payload=dict(row.payload),
        created_at=row.created_at,
        published_at=row.published_at,
        attempt_count=row.attempt_count,
        last_error=row.last_error,
    )


def _capture_view(row: models.Email) -> EmailCaptureView:
    return EmailCaptureView(
        id=row.id,
        source_account_id=row.source_account_id,
        source_email_id=row.source_email_id,
        source_blob_id=row.source_blob_id,
        source_status=row.source_status,
        source_generation=row.source_generation,
        raw_capture_status=row.raw_capture_status,
        raw_object_key=row.raw_object_key,
        raw_sha256=row.raw_sha256,
    )


def _participants(email: SourceEmail) -> list[dict[str, object]]:
    roles = (
        ("sender", email.sender),
        ("from", email.from_),
        ("to", email.to),
        ("cc", email.cc),
        ("bcc", email.bcc),
        ("reply_to", email.reply_to),
    )
    participants: list[dict[str, object]] = []
    for role, addresses in roles:
        for seq, address in enumerate(addresses):
            participants.append(
                {
                    "role": role,
                    "name": address.name,
                    "address": address.email,
                    "seq": seq,
                }
            )
    return participants
