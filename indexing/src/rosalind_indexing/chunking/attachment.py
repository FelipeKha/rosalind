"""Attachment-text chunking strategy."""

from __future__ import annotations

import uuid

from rosalind_contracts import (
    AttachmentRef,
    IndexableContentRef,
    IndexingSourceEmailRef,
)

from rosalind_indexing.chunking.common import build_source_chunks
from rosalind_indexing.domain.chunks import (
    ChunkDraft,
    ChunkingParams,
    ChunkKind,
)
from rosalind_indexing.domain.prefix import PrefixContext, build_prefix
from rosalind_indexing.domain.tokens import TokenCounter


def _prefix_context(
    email: IndexingSourceEmailRef, attachment: AttachmentRef
) -> PrefixContext:
    senders = email.senders()
    return PrefixContext(
        subject=email.subject,
        sender=senders[0].display if senders else "",
        recipients=(),
        date=email.sent_at or email.received_at,
        attachment_filename=attachment.filename,
    )


def build_attachment_chunks(
    *,
    content: IndexableContentRef,
    email: IndexingSourceEmailRef,
    attachment: AttachmentRef,
    counter: TokenCounter,
    params: ChunkingParams,
    version: str,
    chunking_profile_id: uuid.UUID,
) -> list[ChunkDraft]:
    prefix = build_prefix(ChunkKind.ATTACHMENT, _prefix_context(email, attachment))
    return build_source_chunks(
        content=content,
        email=email,
        attachment=attachment,
        kind=ChunkKind.ATTACHMENT,
        prefix=prefix,
        counter=counter,
        params=params,
        version=version,
        chunking_profile_id=chunking_profile_id,
        max_chunks=params.max_chunks_per_attachment,
    )
