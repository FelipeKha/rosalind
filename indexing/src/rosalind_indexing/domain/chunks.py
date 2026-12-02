"""Chunk value objects and versioning.

A chunk is the unit of retrieval: a passage of email body or attachment text,
prefixed with context so it reads standalone, carrying denormalized filter
columns and provenance back to the exact extracted-content version.

Pure — no SQLAlchemy, no I/O.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

# A fixed, Rosalind-specific namespace for deterministic chunk UUIDs. Must never
# change, or previously-built chunk ids (and stored embeddings referencing them)
# would drift.
CHUNK_NAMESPACE = uuid.UUID("1b4e28ba-2fa1-4d63-b3f0-8a3c4b8e9f01")

# Manual versions of the chunker and prefix templates. Bump these when the
# corresponding pure logic changes; they feed ``index_version``.
CHUNKER_VERSION = "chunker/1"
PREFIX_VERSION = "prefix/1"


class ChunkKind(StrEnum):
    """The source a chunk is cut from."""

    EMAIL_BODY = "email_body"
    EMAIL_QUOTE = "email_quote"
    ATTACHMENT = "attachment"

    @property
    def embeddable(self) -> bool:
        return self is not ChunkKind.EMAIL_QUOTE


@dataclass(frozen=True)
class ChunkingParams:
    """Token budgets and caps for the chunker."""

    target_tokens: int
    max_tokens: int
    overlap_tokens: int
    min_tail_tokens: int
    max_quote_tokens_per_email: int = 1200
    max_chunks_per_attachment: int = 20
    include_signature: bool = True


@dataclass(frozen=True)
class ChunkSpan:
    """A chunk as code-point offsets into its source text.

    ``start``/``end`` include any overlap prefix; the non-overlap content of
    chunk ``i`` is ``text[(spans[i - 1].end if i else start) : end]``.
    """

    seq: int
    start: int
    end: int


@dataclass(frozen=True)
class ChunkDraft:
    """One fully-formed chunk ready to persist."""

    id: uuid.UUID
    resource_id: uuid.UUID
    resource_type: str
    source_account_id: uuid.UUID
    content_id: uuid.UUID
    source_generation: int
    chunk_kind: ChunkKind
    attachment_id: uuid.UUID | None
    chunking_profile_id: uuid.UUID
    seq: int
    text: str
    text_for_index: str
    text_sha256: str
    token_count: int
    language: str | None
    provenance: dict[str, object]
    sent_at: datetime | None
    sender_handle: str
    recipient_handles: tuple[str, ...]
    participant_handles: tuple[str, ...]
    direction: str
    has_attachment: bool
    is_trash_or_spam: bool
    tags: tuple[str, ...] = field(default_factory=tuple)


def chunk_id(
    content_id: uuid.UUID,
    chunking_profile_id: uuid.UUID,
    kind: ChunkKind,
    seq: int,
) -> uuid.UUID:
    """Deterministic chunk id from its uniqueness key."""
    return uuid.uuid5(
        CHUNK_NAMESPACE,
        f"{content_id}:{chunking_profile_id}:{kind.value}:{seq}",
    )


def params_digest(params: ChunkingParams) -> str:
    """Deterministic hash over the chunking parameters."""
    digest = hashlib.sha256()
    for name in (
        "target_tokens",
        "max_tokens",
        "overlap_tokens",
        "min_tail_tokens",
        "max_quote_tokens_per_email",
        "max_chunks_per_attachment",
        "include_signature",
    ):
        value = str(getattr(params, name))
        digest.update(len(value.encode("utf-8")).to_bytes(8, "big"))
        digest.update(value.encode("utf-8"))
    return digest.hexdigest()


def index_version(counter_version: str, params: ChunkingParams) -> str:
    """Chunker + prefix + tokenizer + params identity for a chunking profile."""
    return (
        f"{CHUNKER_VERSION}+{PREFIX_VERSION}+{counter_version}+{params_digest(params)}"
    )
