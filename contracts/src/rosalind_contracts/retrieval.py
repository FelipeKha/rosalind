"""Versioned wire contract between the retrieval and RAG services.

Pure standard library only, matching :mod:`rosalind_contracts.events`. The
retrieval service serialises these values; the RAG service decodes them. Values
carry identifiers, text and scores only — never credentials or tokens.

Identifiers are strings on the wire so neither service has to share domain
types. Each side maps them to its own UUID types.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Self, cast

from rosalind_contracts.events import ContractError
from rosalind_contracts.versions import RETRIEVAL_API_VERSION

__all__ = [
    "EvidenceItem",
    "RetrievalFilters",
    "RetrievalRequest",
    "RetrievalResponse",
    "RetrievalWarning",
    "SEARCH_MODES",
    "RETRIEVAL_API_VERSION",
]

SEARCH_MODES = frozenset({"hybrid", "lexical", "semantic"})
_SORTS = frozenset({"relevance", "date_desc", "date_asc"})
_GROUP_BY = frozenset({"message", "thread"})
_VIEWS = frozenset({"metadata", "snippet", "full"})


@dataclass(frozen=True, slots=True)
class RetrievalFilters:
    """Normalised search filters.

    Lists are OR within a field; different fields are AND. An empty tuple means
    "no constraint".
    """

    sender: tuple[str, ...] = ()
    recipient: tuple[str, ...] = ()
    participant: tuple[str, ...] = ()
    date_from: str | None = None
    date_before: str | None = None
    has_attachment: bool | None = None
    thread_of: str | None = None
    source_accounts: tuple[str, ...] = ()
    include_trash_spam: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "sender": list(self.sender),
            "recipient": list(self.recipient),
            "participant": list(self.participant),
            "date_from": self.date_from,
            "date_before": self.date_before,
            "has_attachment": self.has_attachment,
            "thread_of": self.thread_of,
            "source_accounts": list(self.source_accounts),
            "include_trash_spam": self.include_trash_spam,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Self:
        return cls(
            sender=_str_tuple(data, "sender"),
            recipient=_str_tuple(data, "recipient"),
            participant=_str_tuple(data, "participant"),
            date_from=_optional_str(data, "date_from"),
            date_before=_optional_str(data, "date_before"),
            has_attachment=_optional_bool(data, "has_attachment"),
            thread_of=_optional_str(data, "thread_of"),
            source_accounts=_str_tuple(data, "source_accounts"),
            include_trash_spam=_optional_bool(data, "include_trash_spam") is True,
        )


@dataclass(frozen=True, slots=True)
class RetrievalRequest:
    """One search request from a client or the RAG service."""

    query: str | None = None
    keywords: str | None = None
    mode: str = "hybrid"
    sort: str | None = None
    group_by: str = "message"
    view: str = "snippet"
    limit: int = 10
    cursor: str | None = None
    max_context_tokens: int | None = None
    filters: RetrievalFilters = field(default_factory=RetrievalFilters)

    def to_dict(self) -> dict[str, object]:
        return {
            "query": self.query,
            "keywords": self.keywords,
            "mode": self.mode,
            "sort": self.sort,
            "group_by": self.group_by,
            "view": self.view,
            "limit": self.limit,
            "cursor": self.cursor,
            "max_context_tokens": self.max_context_tokens,
            "filters": self.filters.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Self:
        mode = _optional_str(data, "mode") or "hybrid"
        if mode not in SEARCH_MODES:
            raise ContractError(f"unsupported search mode {mode!r}")
        sort = _optional_str(data, "sort")
        if sort is not None and sort not in _SORTS:
            raise ContractError(f"unsupported sort {sort!r}")
        group_by = _optional_str(data, "group_by") or "message"
        if group_by not in _GROUP_BY:
            raise ContractError(f"unsupported group_by {group_by!r}")
        view = _optional_str(data, "view") or "snippet"
        if view not in _VIEWS:
            raise ContractError(f"unsupported view {view!r}")
        raw_filters = data.get("filters")
        if raw_filters is None:
            filters = RetrievalFilters()
        elif isinstance(raw_filters, Mapping):
            filters = RetrievalFilters.from_dict(
                cast(Mapping[str, object], raw_filters)
            )
        else:
            raise ContractError("'filters' must be an object")
        return cls(
            query=_optional_str(data, "query"),
            keywords=_optional_str(data, "keywords"),
            mode=mode,
            sort=sort,
            group_by=group_by,
            view=view,
            limit=_require_int(data, "limit"),
            cursor=_optional_str(data, "cursor"),
            max_context_tokens=_optional_int(data, "max_context_tokens"),
            filters=filters,
        )


@dataclass(frozen=True, slots=True)
class EvidenceItem:
    """One ranked result: a chunk plus its canonical source metadata."""

    resource_id: str
    chunk_id: str
    thread_id: str | None
    source_account_id: str
    subject: str | None
    sender: str
    recipients: tuple[str, ...]
    sent_at: str | None
    matched_in: str
    chunk_kind: str
    seq: int
    score: float | None
    snippet: str | None
    text: str | None

    def to_dict(self) -> dict[str, object]:
        return {
            "resource_id": self.resource_id,
            "chunk_id": self.chunk_id,
            "thread_id": self.thread_id,
            "source_account_id": self.source_account_id,
            "subject": self.subject,
            "sender": self.sender,
            "recipients": list(self.recipients),
            "sent_at": self.sent_at,
            "matched_in": self.matched_in,
            "chunk_kind": self.chunk_kind,
            "seq": self.seq,
            "score": self.score,
            "snippet": self.snippet,
            "text": self.text,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Self:
        return cls(
            resource_id=_require_str(data, "resource_id"),
            chunk_id=_require_str(data, "chunk_id"),
            thread_id=_optional_str(data, "thread_id"),
            source_account_id=_require_str(data, "source_account_id"),
            subject=_optional_str(data, "subject"),
            sender=_optional_str(data, "sender") or "",
            recipients=_str_tuple(data, "recipients"),
            sent_at=_optional_str(data, "sent_at"),
            matched_in=_optional_str(data, "matched_in") or "body",
            chunk_kind=_optional_str(data, "chunk_kind") or "email_body",
            seq=_optional_int(data, "seq") or 0,
            score=_optional_float(data, "score"),
            snippet=_optional_str(data, "snippet"),
            text=_optional_str(data, "text"),
        )


@dataclass(frozen=True, slots=True)
class RetrievalWarning:
    code: str
    message: str
    field_name: str | None = None
    suggestion: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "message": self.message,
            "field_name": self.field_name,
            "suggestion": self.suggestion,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Self:
        return cls(
            code=_require_str(data, "code"),
            message=_require_str(data, "message"),
            field_name=_optional_str(data, "field_name"),
            suggestion=_optional_str(data, "suggestion"),
        )


@dataclass(frozen=True, slots=True)
class RetrievalResponse:
    request_id: str
    environment_id: str
    mode_effective: str
    results: tuple[EvidenceItem, ...]
    applied_filters: Mapping[str, object]
    warnings: tuple[RetrievalWarning, ...] = ()
    next_cursor: str | None = None
    total_estimate: int | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "request_id": self.request_id,
            "environment_id": self.environment_id,
            "mode_effective": self.mode_effective,
            "results": [item.to_dict() for item in self.results],
            "applied_filters": dict(self.applied_filters),
            "warnings": [warning.to_dict() for warning in self.warnings],
            "next_cursor": self.next_cursor,
            "total_estimate": self.total_estimate,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Self:
        raw_results = data.get("results", [])
        if not isinstance(raw_results, list):
            raise ContractError("'results' must be a list")
        results: list[EvidenceItem] = []
        for raw in raw_results:
            if not isinstance(raw, Mapping):
                raise ContractError("each result must be an object")
            results.append(EvidenceItem.from_dict(cast(Mapping[str, object], raw)))

        raw_warnings = data.get("warnings", [])
        if not isinstance(raw_warnings, list):
            raise ContractError("'warnings' must be a list")
        warnings: list[RetrievalWarning] = []
        for raw in raw_warnings:
            if not isinstance(raw, Mapping):
                raise ContractError("each warning must be an object")
            warnings.append(RetrievalWarning.from_dict(cast(Mapping[str, object], raw)))

        applied = data.get("applied_filters", {})
        if not isinstance(applied, Mapping):
            raise ContractError("'applied_filters' must be an object")

        return cls(
            request_id=_require_uuid_str(data, "request_id"),
            environment_id=_require_uuid_str(data, "environment_id"),
            mode_effective=_optional_str(data, "mode_effective") or "hybrid",
            results=tuple(results),
            applied_filters=dict(cast(Mapping[str, object], applied)),
            warnings=tuple(warnings),
            next_cursor=_optional_str(data, "next_cursor"),
            total_estimate=_optional_int(data, "total_estimate"),
        )


def _require_str(data: Mapping[str, object], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise ContractError(f"{key!r} must be a non-empty string")
    return value


def _optional_str(data: Mapping[str, object], key: str) -> str | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ContractError(f"{key!r} must be a string or null")
    return value


def _require_uuid_str(data: Mapping[str, object], key: str) -> str:
    value = _require_str(data, key)
    try:
        uuid.UUID(value)
    except ValueError as exc:
        raise ContractError(f"{key!r} must be a UUID string") from exc
    return value


def _require_int(data: Mapping[str, object], key: str) -> int:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ContractError(f"{key!r} must be an integer")
    return value


def _optional_int(data: Mapping[str, object], key: str) -> int | None:
    value = data.get(key)
    if value is None:
        return None
    return _require_int(data, key)


def _optional_bool(data: Mapping[str, object], key: str) -> bool | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, bool):
        raise ContractError(f"{key!r} must be a boolean or null")
    return value


def _optional_float(data: Mapping[str, object], key: str) -> float | None:
    value = data.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractError(f"{key!r} must be a number or null")
    return float(value)


def _str_tuple(data: Mapping[str, object], key: str) -> tuple[str, ...]:
    value = data.get(key, [])
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)):
        raise ContractError(f"{key!r} must be a list of strings")
    items: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ContractError(f"{key!r} must be a list of strings")
        items.append(item)
    return tuple(items)
