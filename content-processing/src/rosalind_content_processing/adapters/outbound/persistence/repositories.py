"""Repositories and unit of work for the ``content`` schema.

``source.emails`` is read with application-level checks; there is no
cross-service foreign key. The unit of work commits the extracted content, run
state and outbox event together.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from rosalind_content_processing.adapters.outbound.persistence import models
from rosalind_content_processing.adapters.outbound.persistence.base import utcnow
from rosalind_content_processing.application.ports.extraction import (
    EmailContext,
    RunState,
)
from rosalind_content_processing.domain.profile import ProcessingProfileSpec

_EMAIL_CONTEXT_SQL = text(
    "SELECT id, source_account_id, source_generation, source_status, "
    "raw_object_key, raw_sha256, raw_capture_status "
    "FROM source.emails WHERE id = :id"
)

_EMAIL_BODY = "email_body"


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
        row = models.ProcessingProfile(
            fingerprint=spec.fingerprint,
            parser_name=spec.parser_name,
            parser_version=spec.parser_version,
            html_normaliser_version=spec.html_normaliser_version,
            body_selection_version=spec.body_selection_version,
            attachment_extractor_versions=dict(spec.attachment_extractor_versions),
            limits=dict(spec.limits),
        )
        self._session.add(row)
        self._session.flush()
        return row.id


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


class ContentUnitOfWork:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.session = session_factory()
        self.email_context = EmailContextRepository(self.session)
        self.profiles = ProfileRepository(self.session)
        self.extractions = ExtractionRepository(self.session)
        self.outbox = ContentOutboxRepository(self.session)

    def __enter__(self) -> ContentUnitOfWork:
        return self

    def __exit__(self, *args: object) -> None:
        self.session.close()

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()
