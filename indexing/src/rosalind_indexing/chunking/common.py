"""Shared chunk construction for a single extracted-content version."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import replace

from rosalind_contracts import (
    AttachmentRef,
    IndexableContentRef,
    IndexingSourceEmailRef,
)

from rosalind_indexing.domain.chunking import chunk_text
from rosalind_indexing.domain.chunks import (
    ChunkDraft,
    ChunkingParams,
    ChunkKind,
    chunk_id,
)
from rosalind_indexing.domain.tokens import TokenCounter

_SEPARATOR = "\n"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sender_and_recipients(
    email: IndexingSourceEmailRef,
) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    senders = email.senders()
    sender_handle = senders[0].address if senders else ""
    recipient_handles = tuple(participant.address for participant in email.recipients())
    participant_handles = tuple(
        participant.address for participant in email.participants
    )
    return sender_handle, recipient_handles, participant_handles


def _draft(
    *,
    content: IndexableContentRef,
    email: IndexingSourceEmailRef,
    kind: ChunkKind,
    attachment_id: uuid.UUID | None,
    chunking_profile_id: uuid.UUID,
    seq: int,
    text: str,
    text_for_index: str,
    token_count: int,
    provenance: dict[str, object],
) -> ChunkDraft:
    sender_handle, recipient_handles, participant_handles = _sender_and_recipients(
        email
    )
    return ChunkDraft(
        id=chunk_id(content.id, chunking_profile_id, kind, seq),
        resource_id=content.resource_id,
        resource_type="email",
        source_account_id=email.source_account_id,
        content_id=content.id,
        source_generation=content.source_generation,
        chunk_kind=kind,
        attachment_id=attachment_id,
        chunking_profile_id=chunking_profile_id,
        seq=seq,
        text=text,
        text_for_index=text_for_index,
        text_sha256=_sha256(text_for_index),
        token_count=token_count,
        language=None,
        provenance=provenance,
        sent_at=email.sent_at or email.received_at,
        sender_handle=sender_handle,
        recipient_handles=recipient_handles,
        participant_handles=participant_handles,
        direction="unknown",
        has_attachment=email.has_attachment,
        is_trash_or_spam=email.source_status == "trashed",
        tags=(),
    )


def build_source_chunks(
    *,
    content: IndexableContentRef,
    email: IndexingSourceEmailRef,
    attachment: AttachmentRef | None,
    kind: ChunkKind,
    prefix: str,
    counter: TokenCounter,
    params: ChunkingParams,
    version: str,
    chunking_profile_id: uuid.UUID,
    max_chunks: int | None = None,
) -> list[ChunkDraft]:
    """Split one content version into persistent chunk drafts."""
    source_text = content.normalised_text or ""
    provenance: dict[str, object] = {
        "source_generation": content.source_generation,
        "content_kind": content.content_kind,
        "content_hash": content.extracted_content_hash,
        "profile_version": version,
    }
    if attachment is not None:
        provenance["filename"] = attachment.filename
        provenance["detected_mime"] = attachment.detected_mime
        provenance["page_count"] = attachment.page_count
        provenance["truncated"] = attachment.truncated

    budget = params.max_tokens - counter.count(prefix) - 1
    if budget <= 0:
        budget = 1
    chunk_params = replace(
        params,
        target_tokens=min(params.target_tokens, budget),
        max_tokens=budget,
    )

    spans = chunk_text(source_text, counter=counter, params=chunk_params)
    if not spans:
        return [
            _draft(
                content=content,
                email=email,
                kind=kind,
                attachment_id=content.attachment_id,
                chunking_profile_id=chunking_profile_id,
                seq=0,
                text="",
                text_for_index=prefix,
                token_count=counter.count(prefix),
                provenance={**provenance, "header_only": True},
            )
        ]

    drafts: list[ChunkDraft] = []
    for span in spans:
        text = source_text[span.start : span.end]
        indexed = f"{prefix}{_SEPARATOR}{text}"
        drafts.append(
            _draft(
                content=content,
                email=email,
                kind=kind,
                attachment_id=content.attachment_id,
                chunking_profile_id=chunking_profile_id,
                seq=span.seq,
                text=text,
                text_for_index=indexed,
                token_count=counter.count(indexed),
                provenance=provenance,
            )
        )
    if max_chunks is not None and len(drafts) > max_chunks:
        return drafts[:max_chunks]
    return drafts
