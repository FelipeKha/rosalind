"""Retrieval domain values (pure; no SQLAlchemy, FastAPI or provider imports)."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

__all__ = [
    "MAX_SNIPPET_CHARS",
    "AppError",
    "Candidate",
    "Evidence",
    "GroupBy",
    "InvalidSearchRequest",
    "ResolvedFilters",
    "ResultView",
    "SearchFilters",
    "SearchMode",
    "SearchRequest",
    "SearchResponse",
    "SearchStrategy",
    "SearchWarning",
    "SortOrder",
    "make_snippet",
    "request_fingerprint",
]

MAX_SNIPPET_CHARS = 800
_ELLIPSIS = "…"


class AppError(Exception):
    """Base class for retrieval application errors."""


class InvalidSearchRequest(AppError):
    """A malformed request; mapped to HTTP 422."""

    def __init__(
        self, field_name: str | None, message: str, hint: str | None = None
    ) -> None:
        super().__init__(message)
        self.field_name = field_name
        self.message = message
        self.hint = hint


class SearchMode(StrEnum):
    HYBRID = "hybrid"
    LEXICAL = "lexical"
    SEMANTIC = "semantic"


class SortOrder(StrEnum):
    RELEVANCE = "relevance"
    DATE_DESC = "date_desc"
    DATE_ASC = "date_asc"


class GroupBy(StrEnum):
    MESSAGE = "message"
    THREAD = "thread"


class ResultView(StrEnum):
    METADATA = "metadata"
    SNIPPET = "snippet"
    FULL = "full"


class SearchStrategy(StrEnum):
    RANKED = "ranked"
    LIST = "list"


@dataclass(frozen=True, slots=True)
class SearchFilters:
    """Raw, unresolved filters as supplied by the caller."""

    sender: frozenset[str] = frozenset()
    recipient: frozenset[str] = frozenset()
    participant: frozenset[str] = frozenset()
    date_from: datetime | None = None
    date_before: datetime | None = None
    has_attachment: bool | None = None
    thread_of: uuid.UUID | None = None
    source_accounts: frozenset[uuid.UUID] = frozenset()
    include_trash_spam: bool = False


@dataclass(frozen=True, slots=True)
class SearchRequest:
    """One search request before scope resolution."""

    query: str | None
    keywords: str | None
    filters: SearchFilters
    sort: SortOrder | None
    group_by: GroupBy
    view: ResultView
    limit: int
    cursor: str | None
    mode: SearchMode

    @property
    def strategy(self) -> SearchStrategy:
        return (
            SearchStrategy.RANKED
            if (self.query or self.keywords)
            else SearchStrategy.LIST
        )


@dataclass(frozen=True, slots=True)
class ResolvedFilters:
    """Filters after scope and thread resolution."""

    senders: frozenset[str] = frozenset()
    recipients: frozenset[str] = frozenset()
    participants: frozenset[str] = frozenset()
    date_from: datetime | None = None
    date_before: datetime | None = None
    has_attachment: bool | None = None
    thread_id: str | None = None
    include_trash_spam: bool = False

    def applied(self) -> dict[str, object]:
        return {
            "sender": sorted(self.senders),
            "recipient": sorted(self.recipients),
            "participant": sorted(self.participants),
            "date_from": self.date_from.isoformat() if self.date_from else None,
            "date_before": self.date_before.isoformat() if self.date_before else None,
            "has_attachment": self.has_attachment,
            "thread_id": self.thread_id,
            "include_trash_spam": self.include_trash_spam,
        }


@dataclass(frozen=True, slots=True)
class Candidate:
    """A fused retrieval candidate."""

    chunk_id: uuid.UUID
    resource_id: uuid.UUID
    fused_rank: int
    fused_score: float
    lexical_rank: int | None = None
    lexical_score: float | None = None
    semantic_rank: int | None = None
    semantic_distance: float | None = None


@dataclass(frozen=True, slots=True)
class Evidence:
    """One ranked result with canonical source metadata."""

    resource_id: uuid.UUID
    chunk_id: uuid.UUID
    thread_id: str | None
    source_account_id: uuid.UUID
    subject: str | None
    sender: str
    recipients: tuple[str, ...]
    sent_at: datetime | None
    matched_in: str
    chunk_kind: str
    seq: int
    score: float | None
    snippet: str | None
    text: str | None


@dataclass(frozen=True, slots=True)
class SearchWarning:
    code: str
    message: str
    field_name: str | None = None
    suggestion: str | None = None


@dataclass(frozen=True, slots=True)
class SearchResponse:
    request_id: uuid.UUID
    environment_id: uuid.UUID
    mode_effective: SearchMode
    results: tuple[Evidence, ...]
    applied_filters: dict[str, object]
    warnings: tuple[SearchWarning, ...]
    next_cursor: str | None
    total_estimate: int | None


def make_snippet(text: str | None, max_chars: int = MAX_SNIPPET_CHARS) -> str | None:
    if text is None:
        return None
    normalized = " ".join(text.split())
    if len(normalized) <= max_chars:
        return normalized
    return normalized[:max_chars].rstrip() + _ELLIPSIS


def _utc_iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat() if value is not None else None


def request_fingerprint(request: SearchRequest, *, index_version: str) -> str:
    """Stable identity of a plan, used to bind pagination cursors."""
    filters = request.filters
    payload = {
        "index_version": index_version,
        "query": request.query,
        "keywords": request.keywords,
        "mode": request.mode.value,
        "sort": request.sort.value if request.sort else None,
        "group_by": request.group_by.value,
        "view": request.view.value,
        "limit": request.limit,
        "filters": {
            "sender": sorted(filters.sender),
            "recipient": sorted(filters.recipient),
            "participant": sorted(filters.participant),
            "date_from": _utc_iso(filters.date_from),
            "date_before": _utc_iso(filters.date_before),
            "has_attachment": filters.has_attachment,
            "thread_of": str(filters.thread_of) if filters.thread_of else None,
            "source_accounts": sorted(str(item) for item in filters.source_accounts),
            "include_trash_spam": filters.include_trash_spam,
        },
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()
