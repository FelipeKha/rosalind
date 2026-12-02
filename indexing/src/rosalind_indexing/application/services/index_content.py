"""Index one extracted-content version into chunks and embeddings.

All reads are fenced against the current source/content generation. Embedding
inference happens before any write, so a provider failure leaves no partial
index; the whole write is committed atomically with the run state and the
``indexing.completed`` outbox event.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from rosalind_contracts import EventType, IndexingCompleted

from rosalind_indexing.application.ports.embedding import Embedder
from rosalind_indexing.application.ports.persistence import (
    ChunkingProfileSpec,
    EmbeddingProfileSpec,
    EmbeddingWrite,
    IndexingUnitOfWork,
)
from rosalind_indexing.chunking import build_chunks
from rosalind_indexing.domain.chunks import ChunkingParams, index_version
from rosalind_indexing.domain.embedding import EmbeddingSpace, validate_vector
from rosalind_indexing.domain.tokens import TokenCounter
from rosalind_indexing.embeddings.batching import embed_texts


@dataclass(frozen=True, slots=True)
class IndexingOutcome:
    status: str  # indexed | already_indexed | stale | skipped
    chunk_count: int = 0
    chunking_profile_id: uuid.UUID | None = None
    embedding_profile_id: uuid.UUID | None = None


class IndexContentService:
    def __init__(
        self,
        *,
        counter: TokenCounter,
        params: ChunkingParams,
        space: EmbeddingSpace,
        embedding_profile_name: str,
        embedder: Embedder | None,
        embed_batch_tokens: int = 4096,
    ) -> None:
        self._counter = counter
        self._params = params
        self._space = space
        self._embedding_profile_name = embedding_profile_name
        self._embedder = embedder
        self._embed_batch_tokens = embed_batch_tokens

    @property
    def version(self) -> str:
        return index_version(self._counter.version, self._params)

    def ensure_profiles(self, uow: IndexingUnitOfWork) -> tuple[uuid.UUID, uuid.UUID]:
        version = self.version
        chunking_profile_id = uow.profiles.get_or_create_chunking(
            ChunkingProfileSpec(
                name="email",
                version=version,
                resource_type="email",
                configuration=_chunk_config(self._params, version),
                configuration_hash=version,
            )
        )
        embedding_profile_id = uow.profiles.get_or_create_embedding(
            EmbeddingProfileSpec(
                name=self._embedding_profile_name,
                space=self._space,
                tokenizer_revision=self._counter.version,
            )
        )
        return chunking_profile_id, embedding_profile_id

    def activate(self, uow: IndexingUnitOfWork) -> tuple[uuid.UUID, uuid.UUID]:
        """Explicitly activate the configured profiles for new retrieval."""
        chunking_profile_id, embedding_profile_id = self.ensure_profiles(uow)
        uow.profiles.set_active(
            resource_type="email",
            chunking_profile_id=chunking_profile_id,
            embedding_profile_id=embedding_profile_id,
        )
        uow.commit()
        return chunking_profile_id, embedding_profile_id

    def index(
        self,
        *,
        uow: IndexingUnitOfWork,
        environment_id: uuid.UUID,
        resource_id: uuid.UUID,
        content_id: uuid.UUID,
        source_generation: int,
        content_hash: str,
        content_kind: str,
        attachment_id: uuid.UUID | None,
        activate: bool = True,
    ) -> IndexingOutcome:
        email = uow.content.get_email(resource_id)
        content = uow.content.get_content(content_id)
        if email is None or content is None:
            return IndexingOutcome(status="skipped")
        if (
            content.resource_id != resource_id
            or content.source_generation != source_generation
            or content.content_kind != content_kind
            or content.attachment_id != attachment_id
            or content.extracted_content_hash != content_hash
            or not content.is_active
        ):
            return IndexingOutcome(status="stale")
        if email.source_generation != source_generation or not email.is_indexable:
            return IndexingOutcome(status="stale")
        if not uow.state.is_current(
            resource_id=resource_id, source_generation=source_generation
        ):
            return IndexingOutcome(status="stale")

        attachment = (
            uow.content.get_attachment(attachment_id)
            if attachment_id is not None
            else None
        )
        if attachment_id is not None and attachment is None:
            return IndexingOutcome(status="stale")

        version = self.version
        chunking_profile_id, embedding_profile_id = self.ensure_profiles(uow)

        chunk_kind = "attachment" if attachment_id is not None else "email_body"
        run = uow.runs.get_or_create(
            resource_id=resource_id,
            content_id=content_id,
            source_generation=source_generation,
            chunk_kind=chunk_kind,
            attachment_id=attachment_id,
            chunking_profile_id=chunking_profile_id,
            embedding_profile_id=embedding_profile_id,
        )
        if run.status == "completed":
            return IndexingOutcome(
                status="already_indexed",
                chunk_count=0,
                chunking_profile_id=chunking_profile_id,
                embedding_profile_id=embedding_profile_id,
            )

        drafts = build_chunks(
            content=content,
            email=email,
            attachment=attachment,
            counter=self._counter,
            params=self._params,
            version=version,
            chunking_profile_id=chunking_profile_id,
        )

        vectors: dict[str, list[float]] = {}
        if self._embedder is not None and drafts:
            vectors = embed_texts(
                self._embedder,
                [draft.text_for_index for draft in drafts],
                self._counter,
                batch_tokens=self._embed_batch_tokens,
            )
            for vector in vectors.values():
                validate_vector(vector, self._space)

        written = uow.chunks.replace_for_content(
            content_id=content_id,
            chunking_profile_id=chunking_profile_id,
            drafts=drafts,
        )
        if vectors:
            uow.embeddings.upsert_many(
                embedding_profile_id=embedding_profile_id,
                writes=[
                    EmbeddingWrite(
                        chunk_id=draft.id,
                        vector=vectors[draft.text_for_index],
                        text_sha256=draft.text_sha256,
                    )
                    for draft in drafts
                    if draft.text_for_index in vectors
                ],
            )
        uow.runs.complete(run.id, chunk_count=written)
        uow.state.mark_active(
            resource_id=resource_id,
            source_generation=source_generation,
            content_id=content_id,
        )
        if activate:
            uow.profiles.set_active(
                resource_type="email",
                chunking_profile_id=chunking_profile_id,
                embedding_profile_id=embedding_profile_id,
            )

        payload = IndexingCompleted(
            source_generation=source_generation,
            content_kind=content_kind,
            attachment_id=attachment_id,
            extracted_content_id=content_id,
            chunking_profile_id=chunking_profile_id,
            embedding_profile_id=embedding_profile_id,
            chunk_count=written,
        ).to_dict()
        payload.update(
            {
                "environment_id": str(environment_id),
                "source_account_id": str(email.source_account_id),
                "resource_id": str(resource_id),
            }
        )
        uow.outbox.enqueue(
            event_type=EventType.INDEXING_COMPLETED.value,
            aggregate_type="email",
            aggregate_id=resource_id,
            aggregate_generation=source_generation,
            payload=payload,
        )
        uow.commit()

        return IndexingOutcome(
            status="indexed",
            chunk_count=written,
            chunking_profile_id=chunking_profile_id,
            embedding_profile_id=embedding_profile_id,
        )


def _chunk_config(params: ChunkingParams, version: str) -> dict[str, object]:
    return {
        "version": version,
        "target_tokens": params.target_tokens,
        "max_tokens": params.max_tokens,
        "overlap_tokens": params.overlap_tokens,
        "min_tail_tokens": params.min_tail_tokens,
        "max_quote_tokens_per_email": params.max_quote_tokens_per_email,
        "max_chunks_per_attachment": params.max_chunks_per_attachment,
        "include_signature": params.include_signature,
    }
