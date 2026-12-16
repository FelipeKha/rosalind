"""Repositories and unit of work for the ``indexing`` schema."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta

from rosalind_contracts import (
    AttachmentRef,
    IndexableContentRef,
    IndexingSourceEmailRef,
    verify_attachment_columns,
    verify_extracted_content_columns,
    verify_indexing_source_email_columns,
)
from sqlalchemy import delete, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, sessionmaker

from rosalind_indexing.application.ports.persistence import (
    ChunkingProfileSpec,
    EmbeddingProfileSpec,
    EmbeddingWrite,
    OutboxRecord,
    ReconcileSummary,
    RunState,
)
from rosalind_indexing.domain.chunks import ChunkDraft
from rosalind_indexing.persistence import models
from rosalind_indexing.persistence.base import utcnow

_MAX_ERROR_CHARS = 500


class ProfileRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_or_create_chunking(self, spec: ChunkingProfileSpec) -> uuid.UUID:
        row = self._session.scalars(
            select(models.ChunkingProfile).where(
                models.ChunkingProfile.configuration_hash == spec.configuration_hash
            )
        ).first()
        if row is not None:
            return row.id
        inserted = self._session.scalar(
            pg_insert(models.ChunkingProfile)
            .values(
                id=uuid.uuid4(),
                name=spec.name,
                version=spec.version,
                resource_type=spec.resource_type,
                configuration=dict(spec.configuration),
                configuration_hash=spec.configuration_hash,
                created_at=utcnow(),
            )
            .on_conflict_do_nothing(index_elements=["configuration_hash"])
            .returning(models.ChunkingProfile.id)
        )
        if inserted is not None:
            return inserted
        existing = self._session.scalars(
            select(models.ChunkingProfile).where(
                models.ChunkingProfile.configuration_hash == spec.configuration_hash
            )
        ).first()
        if existing is None:
            raise LookupError("chunking profile disappeared during creation")
        return existing.id

    def get_or_create_embedding(self, spec: EmbeddingProfileSpec) -> uuid.UUID:
        space = spec.space
        row = self._session.scalars(
            select(models.EmbeddingProfile).where(
                models.EmbeddingProfile.name == spec.name,
                models.EmbeddingProfile.model_revision == space.revision,
            )
        ).first()
        if row is not None:
            return row.id
        inserted = self._session.scalar(
            pg_insert(models.EmbeddingProfile)
            .values(
                id=uuid.uuid4(),
                name=spec.name,
                model_name=space.model_id,
                model_revision=space.revision,
                tokenizer_revision=spec.tokenizer_revision,
                dimensions=space.dimension,
                dtype=space.dtype,
                distance_metric="cosine",
                normalization="unit" if space.normalized else "none",
                configuration={"column": space.column},
                status="active",
                created_at=utcnow(),
            )
            .on_conflict_do_nothing(index_elements=["name", "model_revision"])
            .returning(models.EmbeddingProfile.id)
        )
        if inserted is not None:
            return inserted
        existing = self._session.scalars(
            select(models.EmbeddingProfile).where(
                models.EmbeddingProfile.name == spec.name,
                models.EmbeddingProfile.model_revision == space.revision,
            )
        ).first()
        if existing is None:
            raise LookupError("embedding profile disappeared during creation")
        return existing.id

    def ensure_active(
        self,
        *,
        resource_type: str,
        chunking_profile_id: uuid.UUID,
        embedding_profile_id: uuid.UUID,
    ) -> None:
        # Explicit activation only: a new profile built by a backfill does not
        # become active merely because it indexed its first resource.
        self._session.execute(
            pg_insert(models.ActiveProfile)
            .values(
                resource_type=resource_type,
                chunking_profile_id=chunking_profile_id,
                embedding_profile_id=embedding_profile_id,
                updated_at=utcnow(),
            )
            .on_conflict_do_nothing(index_elements=["resource_type"])
        )
        self._session.flush()

    def set_active(
        self,
        *,
        resource_type: str,
        chunking_profile_id: uuid.UUID,
        embedding_profile_id: uuid.UUID,
    ) -> None:
        self._session.execute(
            pg_insert(models.ActiveProfile)
            .values(
                resource_type=resource_type,
                chunking_profile_id=chunking_profile_id,
                embedding_profile_id=embedding_profile_id,
                updated_at=utcnow(),
            )
            .on_conflict_do_update(
                index_elements=["resource_type"],
                set_={
                    "chunking_profile_id": chunking_profile_id,
                    "embedding_profile_id": embedding_profile_id,
                    "updated_at": utcnow(),
                },
            )
        )
        self._session.flush()


class ChunkRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def replace_for_content(
        self,
        *,
        content_id: uuid.UUID,
        chunking_profile_id: uuid.UUID,
        drafts: Sequence[ChunkDraft],
    ) -> int:
        self._session.execute(
            delete(models.Chunk).where(
                models.Chunk.content_id == content_id,
                models.Chunk.chunking_profile_id == chunking_profile_id,
            )
        )
        for draft in drafts:
            self._session.add(_chunk_row(draft))
        self._session.flush()
        return len(drafts)

    def delete_for_resource(self, resource_id: uuid.UUID) -> int:
        result = self._session.execute(
            delete(models.Chunk).where(models.Chunk.resource_id == resource_id)
        )
        self._session.flush()
        return int(getattr(result, "rowcount", 0) or 0)


class EmbeddingRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def upsert_many(
        self,
        *,
        embedding_profile_id: uuid.UUID,
        writes: Sequence[EmbeddingWrite],
    ) -> int:
        written = 0
        for write in writes:
            row = self._session.scalars(
                select(models.Embedding).where(
                    models.Embedding.chunk_id == write.chunk_id,
                    models.Embedding.embedding_profile_id == embedding_profile_id,
                )
            ).first()
            if row is None:
                row = models.Embedding(
                    chunk_id=write.chunk_id,
                    embedding_profile_id=embedding_profile_id,
                    vector=write.vector,
                    text_sha256=write.text_sha256,
                )
                self._session.add(row)
                written += 1
            elif row.text_sha256 != write.text_sha256:
                row.vector = write.vector
                row.text_sha256 = write.text_sha256
                written += 1
        self._session.flush()
        return written


class RunRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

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
    ) -> RunState:
        row = self._session.scalars(
            select(models.IndexingRun).where(
                models.IndexingRun.resource_id == resource_id,
                models.IndexingRun.content_id == content_id,
                models.IndexingRun.chunking_profile_id == chunking_profile_id,
                models.IndexingRun.embedding_profile_id == embedding_profile_id,
            )
        ).first()
        if row is not None:
            return RunState(id=row.id, status=row.status)
        row = models.IndexingRun(
            resource_id=resource_id,
            content_id=content_id,
            source_generation=source_generation,
            chunk_kind=chunk_kind,
            attachment_id=attachment_id,
            chunking_profile_id=chunking_profile_id,
            embedding_profile_id=embedding_profile_id,
            status="processing",
            attempt_count=1,
            started_at=utcnow(),
        )
        self._session.add(row)
        self._session.flush()
        return RunState(id=row.id, status="processing")

    def complete(self, run_id: uuid.UUID, *, chunk_count: int) -> None:
        row = self._session.get(models.IndexingRun, run_id)
        if row is None:
            raise LookupError(f"indexing run {run_id} not found")
        row.status = "completed"
        row.chunk_count = chunk_count
        row.completed_at = utcnow()
        self._session.flush()

    def fail(self, run_id: uuid.UUID, *, error_code: str, error_message: str) -> None:
        row = self._session.get(models.IndexingRun, run_id)
        if row is None:
            raise LookupError(f"indexing run {run_id} not found")
        row.status = "failed"
        row.error_code = error_code
        row.error_message = error_message[:1000]
        row.completed_at = utcnow()
        self._session.flush()

    def mark_deleted(self, resource_id: uuid.UUID) -> int:
        rows = self._session.scalars(
            select(models.IndexingRun).where(
                models.IndexingRun.resource_id == resource_id
            )
        ).all()
        for row in rows:
            row.status = "deleted"
            row.completed_at = utcnow()
        self._session.flush()
        return len(rows)


class ResourceStateRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def current(self, resource_id: uuid.UUID) -> tuple[int, str] | None:
        row = self._session.get(models.ResourceIndexState, resource_id)
        if row is None:
            return None
        return row.current_generation, row.availability_status

    def is_current(self, *, resource_id: uuid.UUID, source_generation: int) -> bool:
        row = self._session.get(models.ResourceIndexState, resource_id)
        if row is None:
            return True
        if source_generation < row.current_generation:
            return False
        if (
            source_generation == row.current_generation
            and row.availability_status != "active"
        ):
            return False
        return True

    def mark_active(
        self,
        *,
        resource_id: uuid.UUID,
        source_generation: int,
        content_id: uuid.UUID,
    ) -> None:
        row = self._session.get(models.ResourceIndexState, resource_id)
        if row is None:
            row = models.ResourceIndexState(
                resource_id=resource_id,
                current_generation=source_generation,
                current_content_id=content_id,
                availability_status="active",
            )
            self._session.add(row)
        else:
            row.current_generation = source_generation
            row.current_content_id = content_id
            row.availability_status = "active"
        self._session.flush()

    def mark_unavailable(
        self, *, resource_id: uuid.UUID, source_generation: int
    ) -> None:
        row = self._session.get(models.ResourceIndexState, resource_id)
        if row is None:
            row = models.ResourceIndexState(
                resource_id=resource_id,
                current_generation=source_generation,
                current_content_id=None,
                availability_status="unavailable",
            )
            self._session.add(row)
        else:
            if source_generation >= row.current_generation:
                row.current_generation = source_generation
            row.availability_status = "unavailable"
        self._session.flush()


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
        row = models.IndexingOutboxEvent(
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
            select(models.IndexingOutboxEvent)
            .where(
                models.IndexingOutboxEvent.published_at.is_(None),
                models.IndexingOutboxEvent.terminal_at.is_(None),
            )
            .order_by(
                models.IndexingOutboxEvent.next_attempt_at,
                models.IndexingOutboxEvent.created_at,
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
            select(models.IndexingOutboxEvent)
            .where(
                models.IndexingOutboxEvent.published_at.is_(None),
                models.IndexingOutboxEvent.terminal_at.is_(None),
                models.IndexingOutboxEvent.next_attempt_at <= now,
                or_(
                    models.IndexingOutboxEvent.lease_expires_at.is_(None),
                    models.IndexingOutboxEvent.lease_expires_at < now,
                ),
            )
            .order_by(
                models.IndexingOutboxEvent.next_attempt_at,
                models.IndexingOutboxEvent.created_at,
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

    def _require(self, event_id: uuid.UUID) -> models.IndexingOutboxEvent:
        row = self._session.get(models.IndexingOutboxEvent, event_id)
        if row is None:
            raise LookupError(f"outbox event {event_id} not found")
        return row


def _outbox_record(row: models.IndexingOutboxEvent) -> OutboxRecord:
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


_EMAIL_SQL = text(
    "SELECT id, source_account_id, source_email_id, source_generation, "
    "source_status, subject, sent_at, received_at, has_attachment, "
    "participants, keywords FROM source.emails WHERE id = :id"
)
_CONTENT_SQL = text(
    "SELECT id, resource_id, source_generation, content_kind, attachment_id, "
    "extracted_content_hash, normalised_text, is_active "
    "FROM content.extracted_contents WHERE id = :id"
)
_ATTACHMENT_SQL = text(
    "SELECT id, resource_id, source_generation, filename, detected_mime, "
    "page_count, truncated FROM content.attachments WHERE id = :id"
)
_ACTIVE_CONTENTS_SQL = text(
    "SELECT id, resource_id, source_generation, content_kind, attachment_id, "
    "extracted_content_hash, normalised_text, is_active "
    "FROM content.extracted_contents "
    "WHERE is_active AND content_kind IN ('email_body', 'attachment_text') "
    "AND (:after IS NULL OR id > :after) "
    "ORDER BY id LIMIT :limit"
)


class ContentReaderRepository:
    """Read-only access to source metadata and extracted content."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_email(self, resource_id: uuid.UUID) -> IndexingSourceEmailRef | None:
        row = self._session.execute(_EMAIL_SQL, {"id": resource_id}).mappings().first()
        return None if row is None else IndexingSourceEmailRef.from_row(dict(row))

    def get_content(self, content_id: uuid.UUID) -> IndexableContentRef | None:
        row = self._session.execute(_CONTENT_SQL, {"id": content_id}).mappings().first()
        return None if row is None else IndexableContentRef.from_row(dict(row))

    def get_attachment(self, attachment_id: uuid.UUID) -> AttachmentRef | None:
        row = (
            self._session.execute(_ATTACHMENT_SQL, {"id": attachment_id})
            .mappings()
            .first()
        )
        return None if row is None else AttachmentRef.from_row(dict(row))

    def list_active_contents(
        self, *, after: uuid.UUID | None, limit: int
    ) -> list[IndexableContentRef]:
        rows = (
            self._session.execute(
                _ACTIVE_CONTENTS_SQL, {"after": after, "limit": limit}
            )
            .mappings()
            .all()
        )
        return [IndexableContentRef.from_row(dict(row)) for row in rows]


def verify_read_contracts(session: Session) -> None:
    """Fail fast if the source/content columns indexing depends on are absent."""
    from sqlalchemy import inspect

    inspector = inspect(session.get_bind())
    verify_indexing_source_email_columns(
        column["name"] for column in inspector.get_columns("emails", schema="source")
    )
    verify_extracted_content_columns(
        column["name"]
        for column in inspector.get_columns("extracted_contents", schema="content")
    )
    verify_attachment_columns(
        column["name"]
        for column in inspector.get_columns("attachments", schema="content")
    )


class ReconcileRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def summary(
        self,
        *,
        chunking_profile_id: uuid.UUID,
        embedding_profile_id: uuid.UUID,
    ) -> ReconcileSummary:
        params = {
            "chunking_profile_id": chunking_profile_id,
            "embedding_profile_id": embedding_profile_id,
        }
        missing_runs = self._session.execute(
            text(
                "SELECT count(*) FROM content.extracted_contents ec "
                "WHERE ec.is_active "
                "AND ec.content_kind IN ('email_body', 'attachment_text') "
                "AND NOT EXISTS ("
                "  SELECT 1 FROM indexing.indexing_runs r "
                "  WHERE r.content_id = ec.id "
                "  AND r.chunking_profile_id = :chunking_profile_id "
                "  AND r.embedding_profile_id = :embedding_profile_id "
                "  AND r.status = 'completed'"
                ")"
            ),
            params,
        ).scalar_one()
        empty_runs = self._session.execute(
            text(
                "SELECT count(*) FROM indexing.indexing_runs "
                "WHERE chunking_profile_id = :chunking_profile_id "
                "AND embedding_profile_id = :embedding_profile_id "
                "AND status = 'completed' AND chunk_count = 0"
            ),
            params,
        ).scalar_one()
        residual_chunks = self._session.execute(
            text(
                "SELECT count(*) FROM indexing.chunks c "
                "JOIN indexing.resource_index_state s "
                "ON s.resource_id = c.resource_id "
                "WHERE s.availability_status <> 'active'"
            )
        ).scalar_one()
        return ReconcileSummary(
            missing_runs=int(missing_runs),
            empty_runs=int(empty_runs),
            residual_chunks=int(residual_chunks),
        )


def _chunk_row(draft: ChunkDraft) -> models.Chunk:
    return models.Chunk(
        id=draft.id,
        resource_id=draft.resource_id,
        resource_type=draft.resource_type,
        source_account_id=draft.source_account_id,
        content_id=draft.content_id,
        source_generation=draft.source_generation,
        chunk_kind=draft.chunk_kind.value,
        attachment_id=draft.attachment_id,
        chunking_profile_id=draft.chunking_profile_id,
        seq=draft.seq,
        text=draft.text,
        text_for_index=draft.text_for_index,
        text_sha256=draft.text_sha256,
        token_count=draft.token_count,
        language=draft.language,
        provenance=dict(draft.provenance),
        sent_at=draft.sent_at,
        sender_handle=draft.sender_handle,
        recipient_handles=list(draft.recipient_handles),
        participant_handles=list(draft.participant_handles),
        direction=draft.direction,
        has_attachment=draft.has_attachment,
        is_trash_or_spam=draft.is_trash_or_spam,
        tags=list(draft.tags),
    )


class IndexingUnitOfWork:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.session = session_factory()
        self.content = ContentReaderRepository(self.session)
        self.profiles = ProfileRepository(self.session)
        self.chunks = ChunkRepository(self.session)
        self.embeddings = EmbeddingRepository(self.session)
        self.runs = RunRepository(self.session)
        self.state = ResourceStateRepository(self.session)
        self.outbox = OutboxRepository(self.session)
        self.reconcile = ReconcileRepository(self.session)

    def __enter__(self) -> IndexingUnitOfWork:
        return self

    def __exit__(self, *args: object) -> None:
        self.session.close()

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()
