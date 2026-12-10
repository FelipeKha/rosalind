"""Indexing activities (all external I/O lives here)."""

from __future__ import annotations

import logging
import uuid

from temporalio import activity

from rosalind_indexing.adapters.outbound.embedding import (
    FlagEmbeddingEmbedder,
    TeiEmbedder,
)
from rosalind_indexing.adapters.outbound.environments import (
    build_environment_resolver,
)
from rosalind_indexing.adapters.outbound.temporal_publisher import (
    TemporalEventPublisher,
    get_temporal_client,
)
from rosalind_indexing.adapters.tokenizer import BgeM3TokenCounter
from rosalind_indexing.application.ports.embedding import Embedder
from rosalind_indexing.application.ports.environments import DataEnvironment
from rosalind_indexing.application.services.delete_indexed_resource import (
    DeleteIndexedResourceService,
)
from rosalind_indexing.application.services.index_content import (
    IndexContentService,
)
from rosalind_indexing.application.services.outbox_relay import OutboxRelay
from rosalind_indexing.config import settings
from rosalind_indexing.domain.chunks import ChunkingParams
from rosalind_indexing.domain.embedding import EmbeddingSpace
from rosalind_indexing.orchestration.contracts import (
    ActivateProfilesInput,
    ActivateProfilesOutcome,
    DeleteIndexedResourceInput,
    DeleteIndexedResourceOutcome,
    DispatchOutboxInput,
    IndexContentInput,
    IndexContentOutcome,
    ListReindexCandidatesInput,
    ReconcileInput,
    ReconcileOutcome,
    ReindexCandidate,
    ReindexCandidateBatch,
)
from rosalind_indexing.orchestration.retry import classify_activity_errors
from rosalind_indexing.persistence import (
    IndexingUnitOfWork,
    create_session_factory,
)

logger = logging.getLogger("rosalind.indexing.processor")

_counter: BgeM3TokenCounter | None = None
_embedder: Embedder | None = None


def _resolve(environment_id: uuid.UUID) -> DataEnvironment:
    return build_environment_resolver().resolve(environment_id)


def _token_counter() -> BgeM3TokenCounter:
    global _counter
    if _counter is None:
        _counter = BgeM3TokenCounter(settings.tokenizer_path, settings.tokenizer_sha256)
    return _counter


def _params() -> ChunkingParams:
    return ChunkingParams(
        target_tokens=settings.chunk_target_tokens,
        max_tokens=settings.chunk_max_tokens,
        overlap_tokens=settings.chunk_overlap_tokens,
        min_tail_tokens=settings.chunk_min_tail_tokens,
        max_chunks_per_attachment=settings.chunk_max_chunks_per_attachment,
        include_signature=settings.chunk_include_signature,
    )


def _space() -> EmbeddingSpace:
    return EmbeddingSpace(
        name=settings.embedding_profile_name,
        model_id=settings.embedding_model_id,
        revision=settings.embedding_model_revision,
        dtype=settings.embedding_dtype,
        dimension=settings.embedding_dimensions,
        normalized=True,
        column="emb",
    )


def _get_embedder() -> Embedder | None:
    global _embedder
    if not settings.embedding_enabled:
        return None
    if _embedder is not None:
        return _embedder
    space = _space()
    if settings.embedder_backend == "tei":
        if not settings.embedder_url:
            raise RuntimeError("embedder_backend=tei requires embedder_url")
        _embedder = TeiEmbedder(settings.embedder_url, space)
    else:
        _embedder = FlagEmbeddingEmbedder(
            space,
            device=settings.embedder_device,
            use_fp16=settings.embedder_use_fp16,
            batch_size=settings.embedder_batch_size,
            max_length=settings.embedder_max_length,
        )
    return _embedder


def _service() -> IndexContentService:
    return IndexContentService(
        counter=_token_counter(),
        params=_params(),
        space=_space(),
        embedding_profile_name=settings.embedding_profile_name,
        embedder=_get_embedder(),
        embed_batch_tokens=settings.embed_batch_tokens,
    )


def _run_index(request: IndexContentInput, *, activate: bool) -> IndexContentOutcome:
    environment = _resolve(request.environment_id)
    factory = create_session_factory(environment.database_url)
    with IndexingUnitOfWork(factory) as unit:
        try:
            outcome = _service().index(
                uow=unit,
                environment_id=environment.id,
                resource_id=request.resource_id,
                content_id=request.content_id,
                source_generation=request.source_generation,
                content_hash=request.content_hash,
                content_kind=request.content_kind,
                attachment_id=request.attachment_id,
                activate=activate,
            )
        except Exception:
            unit.rollback()
            raise
    logger.info(
        "content_indexed",
        extra={
            "resource_id": str(request.resource_id),
            "content_id": str(request.content_id),
            "source_generation": request.source_generation,
            "status": outcome.status,
            "chunks": outcome.chunk_count,
        },
    )
    return IndexContentOutcome(
        status=outcome.status,
        chunk_count=outcome.chunk_count,
        chunking_profile_id=outcome.chunking_profile_id,
        embedding_profile_id=outcome.embedding_profile_id,
    )


@activity.defn
@classify_activity_errors
def index_content(request: IndexContentInput) -> IndexContentOutcome:
    return _run_index(request, activate=True)


@activity.defn
@classify_activity_errors
def reindex_content(request: IndexContentInput) -> IndexContentOutcome:
    return _run_index(request, activate=False)


@activity.defn
@classify_activity_errors
def list_reindex_candidates(
    request: ListReindexCandidatesInput,
) -> ReindexCandidateBatch:
    environment = _resolve(request.environment_id)
    factory = create_session_factory(environment.database_url)
    with IndexingUnitOfWork(factory) as unit:
        try:
            _service().ensure_profiles(unit)
            unit.commit()
            contents = unit.content.list_active_contents(
                after=request.after, limit=request.limit
            )
        except Exception:
            unit.rollback()
            raise
    items = tuple(
        ReindexCandidate(
            resource_id=content.resource_id,
            content_id=content.id,
            source_generation=content.source_generation,
            content_hash=content.extracted_content_hash,
            content_kind=content.content_kind,
            attachment_id=content.attachment_id,
        )
        for content in contents
    )
    next_cursor = items[-1].content_id if len(items) == request.limit else None
    return ReindexCandidateBatch(items=items, next_cursor=next_cursor)


@activity.defn
@classify_activity_errors
def activate_profiles(request: ActivateProfilesInput) -> ActivateProfilesOutcome:
    environment = _resolve(request.environment_id)
    factory = create_session_factory(environment.database_url)
    with IndexingUnitOfWork(factory) as unit:
        try:
            chunking_id, embedding_id = _service().activate(unit)
        except Exception:
            unit.rollback()
            raise
    logger.info(
        "profiles_activated",
        extra={
            "chunking_profile_id": str(chunking_id),
            "embedding_profile_id": str(embedding_id),
        },
    )
    return ActivateProfilesOutcome(
        chunking_profile_id=chunking_id, embedding_profile_id=embedding_id
    )


@activity.defn
@classify_activity_errors
def reconcile_environment(request: ReconcileInput) -> ReconcileOutcome:
    environment = _resolve(request.environment_id)
    factory = create_session_factory(environment.database_url)
    with IndexingUnitOfWork(factory) as unit:
        try:
            chunking_id, embedding_id = _service().ensure_profiles(unit)
            summary = unit.reconcile.summary(
                chunking_profile_id=chunking_id,
                embedding_profile_id=embedding_id,
            )
            unit.commit()
        except Exception:
            unit.rollback()
            raise
    logger.info(
        "index_reconciled",
        extra={
            "missing_runs": summary.missing_runs,
            "empty_runs": summary.empty_runs,
            "residual_chunks": summary.residual_chunks,
        },
    )
    return ReconcileOutcome(
        missing_runs=summary.missing_runs,
        empty_runs=summary.empty_runs,
        residual_chunks=summary.residual_chunks,
    )


@activity.defn
@classify_activity_errors
def delete_indexed_resource(
    request: DeleteIndexedResourceInput,
) -> DeleteIndexedResourceOutcome:
    environment = _resolve(request.environment_id)
    factory = create_session_factory(environment.database_url)
    with IndexingUnitOfWork(factory) as unit:
        try:
            outcome = DeleteIndexedResourceService().delete(
                uow=unit,
                resource_id=request.resource_id,
                source_generation=request.source_generation,
                reason=request.reason,
            )
        except Exception:
            unit.rollback()
            raise
    logger.info(
        "resource_index_deleted",
        extra={
            "resource_id": str(request.resource_id),
            "source_generation": request.source_generation,
            "status": outcome.status,
            "chunks": outcome.deleted_chunks,
        },
    )
    return DeleteIndexedResourceOutcome(
        status=outcome.status, deleted_chunks=outcome.deleted_chunks
    )


@activity.defn
@classify_activity_errors
async def dispatch_indexing_outbox(request: DispatchOutboxInput) -> int:
    environment = _resolve(request.environment_id)
    factory = create_session_factory(environment.database_url)
    client = await get_temporal_client()
    publisher = TemporalEventPublisher(
        client,
        id_prefix=f"indexing:{environment.id}",
        task_queue=settings.temporal_task_queue,
        workflow_types={},
    )
    relay = OutboxRelay(
        publisher,
        max_attempts=settings.outbox_max_attempts,
        retry_base_seconds=settings.outbox_retry_base_seconds,
        retry_max_seconds=settings.outbox_retry_max_seconds,
        lease_seconds=settings.outbox_lease_seconds,
    )
    with IndexingUnitOfWork(factory) as unit:
        return await relay.relay(unit, limit=settings.outbox_batch_limit)
