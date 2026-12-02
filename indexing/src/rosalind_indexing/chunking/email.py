"""Email-body chunking strategy."""

from __future__ import annotations

import uuid

from rosalind_contracts import IndexableContentRef, IndexingSourceEmailRef

from rosalind_indexing.chunking.common import build_source_chunks
from rosalind_indexing.domain.chunks import (
    ChunkDraft,
    ChunkingParams,
    ChunkKind,
)
from rosalind_indexing.domain.prefix import PrefixContext, build_prefix
from rosalind_indexing.domain.tokens import TokenCounter


def _prefix_context(email: IndexingSourceEmailRef) -> PrefixContext:
    senders = email.senders()
    return PrefixContext(
        subject=email.subject,
        sender=senders[0].display if senders else "",
        recipients=tuple(p.display for p in email.recipients()),
        date=email.sent_at or email.received_at,
    )


def build_email_chunks(
    *,
    content: IndexableContentRef,
    email: IndexingSourceEmailRef,
    counter: TokenCounter,
    params: ChunkingParams,
    version: str,
    chunking_profile_id: uuid.UUID,
) -> list[ChunkDraft]:
    prefix = build_prefix(ChunkKind.EMAIL_BODY, _prefix_context(email))
    return build_source_chunks(
        content=content,
        email=email,
        attachment=None,
        kind=ChunkKind.EMAIL_BODY,
        prefix=prefix,
        counter=counter,
        params=params,
        version=version,
        chunking_profile_id=chunking_profile_id,
    )
