"""Resource-specific chunking strategies behind a common builder."""

from __future__ import annotations

import uuid

from rosalind_contracts import (
    AttachmentRef,
    IndexableContentRef,
    IndexingSourceEmailRef,
)

from rosalind_indexing.chunking.attachment import build_attachment_chunks
from rosalind_indexing.chunking.email import build_email_chunks
from rosalind_indexing.domain.chunks import ChunkDraft, ChunkingParams
from rosalind_indexing.domain.tokens import TokenCounter

__all__ = ["build_attachment_chunks", "build_chunks", "build_email_chunks"]


def build_chunks(
    *,
    content: IndexableContentRef,
    email: IndexingSourceEmailRef,
    attachment: AttachmentRef | None,
    counter: TokenCounter,
    params: ChunkingParams,
    version: str,
    chunking_profile_id: uuid.UUID,
) -> list[ChunkDraft]:
    """Dispatch to the strategy for this extracted-content kind."""
    if content.content_kind == "attachment_text":
        if attachment is None:
            raise ValueError(
                f"attachment content {content.id} has no attachment metadata"
            )
        return build_attachment_chunks(
            content=content,
            email=email,
            attachment=attachment,
            counter=counter,
            params=params,
            version=version,
            chunking_profile_id=chunking_profile_id,
        )
    return build_email_chunks(
        content=content,
        email=email,
        counter=counter,
        params=params,
        version=version,
        chunking_profile_id=chunking_profile_id,
    )
