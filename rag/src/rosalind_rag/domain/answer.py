"""RAG domain values (pure; the retrieval wire types come from contracts)."""

from __future__ import annotations

from dataclasses import dataclass, field

from rosalind_contracts import RetrievalFilters

__all__ = [
    "AnswerRequest",
    "AnswerResponse",
    "Citation",
    "ContextBlock",
    "EvidenceBlock",
]


@dataclass(frozen=True, slots=True)
class AnswerRequest:
    query: str
    mode: str = "hybrid"
    limit: int = 10
    max_context_tokens: int | None = None
    filters: RetrievalFilters = field(default_factory=RetrievalFilters)


@dataclass(frozen=True, slots=True)
class EvidenceBlock:
    """One piece of evidence rendered into the prompt with a stable marker."""

    marker: str  # e.g. "E1"
    resource_id: str
    chunk_id: str
    thread_id: str | None
    subject: str | None
    sender: str
    sent_at: str | None
    text: str


@dataclass(frozen=True, slots=True)
class ContextBlock:
    blocks: tuple[EvidenceBlock, ...]
    skipped: int
    estimated_tokens: int


@dataclass(frozen=True, slots=True)
class Citation:
    marker: str
    resource_id: str
    chunk_id: str
    thread_id: str | None
    subject: str | None
    sender: str
    sent_at: str | None
    quoted_text: str


@dataclass(frozen=True, slots=True)
class AnswerResponse:
    request_id: str
    retrieval_request_id: str
    answer: str
    citations: tuple[Citation, ...]
    insufficient_evidence: bool
    warnings: tuple[str, ...]
    model: str | None
