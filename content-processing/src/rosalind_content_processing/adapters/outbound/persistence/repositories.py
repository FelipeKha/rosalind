"""Repositories and unit of work for the ``content`` schema.

``source.emails`` is read with application-level checks; there is no
cross-service foreign key. The unit of work commits the extracted content, run
state and outbox event together.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, sessionmaker

from rosalind_content_processing.adapters.outbound.persistence import models
from rosalind_content_processing.adapters.outbound.persistence.base import utcnow
from rosalind_content_processing.application.ports.extraction import (
    EmailContext,
    OutboxRecord,
    RunState,
)
from rosalind_content_processing.domain.mime import ParsedAttachment
from rosalind_content_processing.domain.profile import ProcessingProfileSpec

_EMAIL_CONTEXT_SQL = text(
    "SELECT id, source_account_id, source_generation, source_status, "
    "raw_object_key, raw_sha256, raw_capture_status "
    "FROM source.emails WHERE id = :id"
)

_EMAIL_BODY = "email_body"
_MAX_ERROR_CHARS = 500


class EmailContextRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, resource_id: uuid.UUID) -> EmailContext | None:
        row = (
            self._session.execute(_EMAIL_CONTEXT_SQL, {"id": resource_id})
            .mappings()
            .first()
        )
        if row is None:
            return None
        return EmailContext(
            resource_id=row["id"],
            source_account_id=row["source_account_id"],
            source_generation=row["source_generation"],
            source_status=row["source_status"],
            raw_object_key=row["raw_object_key"],
            raw_sha256=row["raw_sha256"],
            raw_capture_status=row["raw_capture_status"],
        )


class ProfileRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_or_create(self, spec: ProcessingProfileSpec) -> uuid.UUID:
        row = self._session.scalars(
            select(models.ProcessingProfile).where(
                models.ProcessingProfile.fingerprint == spec.fingerprint
            )
        ).first()
        if row is not None:
            return row.id
        inserted = self._session.scalar(
            pg_insert(models.ProcessingProfile)
            .values(
                id=uuid.uuid4(),
                fingerprint=spec.fingerprint,
                parser_name=spec.parser_name,
                parser_version=spec.parser_version,
                html_normaliser_version=spec.html_normaliser_version,
                body_selection_version=spec.body_selection_version,
                attachment_extractor_versions=dict(spec.attachment_extractor_versions),
                limits=dict(spec.limits),
                created_at=utcnow(),
            )
            .on_conflict_do_nothing(index_elements=["fingerprint"])
            .returning(models.ProcessingProfile.id)
        )
        if inserted is not None:
            return inserted
        existing = self._session.scalars(
            select(models.ProcessingProfile).where(
                models.ProcessingProfile.fingerprint == spec.fingerprint
            )
        ).first()
        if existing is None:
            raise LookupError("processing profile disappeared during creation")
        return existing.id

    def get_by_fingerprint(self, fingerprint: str) -> uuid.UUID | None:
        row = self._session.scalars(
            select(models.ProcessingProfile).where(
                models.ProcessingProfile.fingerprint == fingerprint
            )
        ).first()
        return None if row is None else row.id


class ExtractionRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_or_create_run(
        self,
        *,
        resource_id: uuid.UUID,
        source_account_id: uuid.UUID,
        source_generation: int,
        processing_profile_id: uuid.UUID,
    ) -> RunState:
        row = self._session.scalars(
            select(models.ExtractionRun).where(
                models.ExtractionRun.resource_id == resource_id,
                models.ExtractionRun.source_generation == source_generation,
                models.ExtractionRun.processing_profile_id == processing_profile_id,
            )
        ).first()
        if row is not None:
            return RunState(id=row.id, status=row.status)
        row = models.ExtractionRun(
            resource_id=resource_id,
            source_account_id=source_account_id,
            source_generation=source_generation,
            processing_profile_id=processing_profile_id,
            status="processing",
            attempt_count=1,
            started_at=utcnow(),
        )
        self._session.add(row)
        self._session.flush()
        return RunState(id=row.id, status="processing")

    def complete_run(self, run_id: uuid.UUID, *, status: str) -> None:
        row = self._session.get(models.ExtractionRun, run_id)
        if row is None:
            raise LookupError(f"extraction run {run_id} not found")
        row.status = status
        row.completed_at = utcnow()
        self._session.flush()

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
    ) -> uuid.UUID:
        row = self._session.scalars(
            select(models.ExtractedContent).where(
                models.ExtractedContent.resource_id == resource_id,
                models.ExtractedContent.source_generation == source_generation,
                models.ExtractedContent.content_kind == _EMAIL_BODY,
                models.ExtractedContent.processing_profile_id == processing_profile_id,
                models.ExtractedContent.attachment_id.is_(None),
            )
        ).first()
        if row is None:
            row = models.ExtractedContent(
                extraction_run_id=run_id,
                resource_id=resource_id,
                source_generation=source_generation,
                processing_profile_id=processing_profile_id,
                content_kind=_EMAIL_BODY,
                attachment_id=None,
                is_active=True,
            )
            self._session.add(row)
        row.extraction_run_id = run_id
        row.original_content_hash = original_content_hash
        row.extracted_content_hash = extracted_content_hash
        row.raw_text = raw_text
        row.normalised_text = normalised_text
        row.original_html = original_html
        row.is_active = True
        self._session.flush()
        return row.id

    def add_diagnostic(
        self,
        *,
        run_id: uuid.UUID,
        category: str,
        detail: str | None,
        terminal: bool,
    ) -> None:
        self._session.add(
            models.ExtractionError(
                extraction_run_id=run_id,
                attachment_id=None,
                category=category,
                detail=detail,
                terminal=terminal,
            )
        )
        self._session.flush()

    def upsert_attachment(
        self,
        *,
        resource_id: uuid.UUID,
        source_generation: int,
        part: ParsedAttachment,
    ) -> uuid.UUID:
        row = self._session.scalars(
            select(models.Attachment).where(
                models.Attachment.resource_id == resource_id,
                models.Attachment.source_generation == source_generation,
                models.Attachment.part_id == part.part_id,
            )
        ).first()
        if row is None:
            row = models.Attachment(
                resource_id=resource_id,
                source_generation=source_generation,
                part_id=part.part_id,
                part_index=part.part_index,
                size_bytes=part.size_bytes,
                sha256=part.sha256,
                extraction_status="pending",
            )
            self._session.add(row)
        row.part_index = part.part_index
        row.filename = part.filename
        row.declared_mime = part.declared_mime
        row.detected_mime = part.detected_mime
        row.disposition = part.disposition
        row.content_id = part.content_id
        row.size_bytes = part.size_bytes
        row.sha256 = part.sha256
        self._session.flush()
        return row.id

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
    ) -> None:
        row = self._session.get(models.Attachment, attachment_id)
        if row is None:
            raise LookupError(f"attachment {attachment_id} not found")
        row.extraction_status = status
        row.extractor_name = extractor_name
        row.extractor_version = extractor_version
        row.error = error
        row.page_count = page_count
        row.truncated = truncated
        self._session.flush()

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
    ) -> uuid.UUID:
        row = self._session.scalars(
            select(models.ExtractedContent).where(
                models.ExtractedContent.resource_id == resource_id,
                models.ExtractedContent.source_generation == source_generation,
                models.ExtractedContent.content_kind == "attachment_text",
                models.ExtractedContent.processing_profile_id == processing_profile_id,
                models.ExtractedContent.attachment_id == attachment_id,
            )
        ).first()
        if row is None:
            row = models.ExtractedContent(
                extraction_run_id=run_id,
                resource_id=resource_id,
                source_generation=source_generation,
                processing_profile_id=processing_profile_id,
                content_kind="attachment_text",
                attachment_id=attachment_id,
                is_active=True,
            )
            self._session.add(row)
        row.extraction_run_id = run_id
        row.original_content_hash = original_content_hash
        row.extracted_content_hash = extracted_content_hash
        row.raw_text = raw_text
        row.normalised_text = normalised_text
        row.is_active = True
        self._session.flush()
        return row.id

    def list_resources_for_profile(
        self, processing_profile_id: uuid.UUID
    ) -> list[tuple[uuid.UUID, int]]:
        rows = self._session.execute(
            select(
                models.ExtractionRun.resource_id,
                models.ExtractionRun.source_generation,
            )
            .where(models.ExtractionRun.processing_profile_id == processing_profile_id)
            .distinct()
        ).all()
        return [(row[0], row[1]) for row in rows]


class ContentOutboxRepository:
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
        row = models.ContentOutboxEvent(
            event_type=event_type,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            aggregate_generation=aggregate_generation,
            payload=payload,
        )
        self._session.add(row)
        self._session.flush()
        return row.id

    def list_pending(self, limit: int = 100) -> list[OutboxRecord]:
        rows = self._session.scalars(
            select(models.ContentOutboxEvent)
            .where(
                models.ContentOutboxEvent.published_at.is_(None),
                models.ContentOutboxEvent.terminal_at.is_(None),
            )
            .order_by(
                models.ContentOutboxEvent.next_attempt_at,
                models.ContentOutboxEvent.created_at,
            )
            .limit(limit)
        ).all()
        return [_outbox_record(row) for row in rows]

    def claim_batch(
        self,
        *,
        worker_id: str,
        limit: int = 100,
        lease_seconds: float = 120.0,
        now: datetime | None = None,
    ) -> list[OutboxRecord]:
        now = now or utcnow()
        lease_until = now + timedelta(seconds=lease_seconds)
        rows = self._session.scalars(
            select(models.ContentOutboxEvent)
            .where(
                models.ContentOutboxEvent.published_at.is_(None),
                models.ContentOutboxEvent.terminal_at.is_(None),
                models.ContentOutboxEvent.next_attempt_at <= now,
                or_(
                    models.ContentOutboxEvent.lease_expires_at.is_(None),
                    models.ContentOutboxEvent.lease_expires_at < now,
                ),
            )
            .order_by(
                models.ContentOutboxEvent.next_attempt_at,
                models.ContentOutboxEvent.created_at,
            )
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).all()
        for row in rows:
            row.locked_at = now
            row.locked_by = worker_id
            row.lease_expires_at = lease_until
        self._session.flush()
        return [_outbox_record(row) for row in rows]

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
        row = self._require(event_id)
        row.attempt_count += 1
        row.last_error = error[:_MAX_ERROR_CHARS]
        row.last_error_code = error_code
        row.terminal_at = utcnow()
        row.locked_at = None
        row.locked_by = None
        row.lease_expires_at = None
        self._session.flush()

    def _require(self, event_id: uuid.UUID) -> models.ContentOutboxEvent:
        row = self._session.get(models.ContentOutboxEvent, event_id)
        if row is None:
            raise LookupError(f"outbox event {event_id} not found")
        return row


def _outbox_record(row: models.ContentOutboxEvent) -> OutboxRecord:
    return OutboxRecord(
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


class PurgeRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def purge_resource(
        self,
        *,
        resource_id: uuid.UUID,
        source_generation: int,
        reason: str,
    ) -> None:
        self._session.execute(
            delete(models.ExtractedContent).where(
                models.ExtractedContent.resource_id == resource_id
            )
        )
        self._session.execute(
            delete(models.Attachment).where(
                models.Attachment.resource_id == resource_id
            )
        )
        self._session.execute(
            delete(models.ExtractionRun).where(
                models.ExtractionRun.resource_id == resource_id
            )
        )
        row = self._session.scalars(
            select(models.PurgeState).where(
                models.PurgeState.resource_id == resource_id,
                models.PurgeState.source_generation == source_generation,
            )
        ).first()
        if row is None:
            row = models.PurgeState(
                resource_id=resource_id,
                source_generation=source_generation,
                reason=reason,
                status="completed",
                completed_at=utcnow(),
            )
            self._session.add(row)
        else:
            row.status = "completed"
            row.completed_at = utcnow()
        self._session.flush()


class ContentUnitOfWork:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.session = session_factory()
        self.email_context = EmailContextRepository(self.session)
        self.profiles = ProfileRepository(self.session)
        self.extractions = ExtractionRepository(self.session)
        self.outbox = ContentOutboxRepository(self.session)
        self.purge = PurgeRepository(self.session)

    def __enter__(self) -> ContentUnitOfWork:
        return self

    def __exit__(self, *args: object) -> None:
        self.session.close()

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()
