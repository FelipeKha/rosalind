"""Retrieval use case: resolve scope, retrieve, fuse, assemble.

This module is framework-free. It depends only on the ports in
:mod:`rosalind_retrieval.application.ports` and pure domain values.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import datetime

from rosalind_retrieval.application.cursor import Cursor, decode, encode
from rosalind_retrieval.application.fusion import fuse
from rosalind_retrieval.application.ports import (
    ActiveProfile,
    DataEnvironment,
    EnvironmentResolver,
    EvidenceMeta,
    PrincipalResolver,
    QueryEmbedder,
    Reranker,
    RetrievalHit,
    RetrievalUnitOfWork,
    UnitOfWorkFactory,
    VerifiedToken,
)
from rosalind_retrieval.domain.search import (
    Evidence,
    GroupBy,
    InvalidSearchRequest,
    ResolvedFilters,
    ResultView,
    SearchFilters,
    SearchMode,
    SearchRequest,
    SearchResponse,
    SearchStrategy,
    SearchWarning,
    SortOrder,
    make_snippet,
    request_fingerprint,
)

__all__ = ["SearchConfig", "SearchService"]

_WARNING_INDEX_UNAVAILABLE = "index_unavailable"
_WARNING_MODE_DEGRADED = "mode_degraded"
_WARNING_QUERY_TRUNCATED = "query_truncated"
_WARNING_LIMIT_CLAMPED = "limit_clamped"
_WARNING_RERANK_SKIPPED = "rerank_skipped"


@dataclass(frozen=True, slots=True)
class SearchConfig:
    max_limit: int
    lexical_k: int
    semantic_k: int
    fused_k: int
    window_k: int
    rrf_k: int
    lexical_weight: float
    semantic_weight: float
    max_chunks_per_item: int
    snippet_max_chars: int
    max_query_chars: int
    index_version: str
    embedding_model_id: str
    embedding_dimensions: int
    reranker: str | None = None
    rerank_k: int = 0
    rerank_max_input_tokens: int = 512


class SearchService:
    def __init__(
        self,
        *,
        config: SearchConfig,
        principal_resolver: PrincipalResolver,
        environment_resolver: EnvironmentResolver,
        uow_factory: UnitOfWorkFactory,
        embedder: QueryEmbedder | None,
        reranker: Reranker | None = None,
    ) -> None:
        self._config = config
        self._principals = principal_resolver
        self._environments = environment_resolver
        self._uow_factory = uow_factory
        self._embedder = embedder
        self._reranker = reranker

    def search(self, token: VerifiedToken, request: SearchRequest) -> SearchResponse:
        account_id = self._principals.resolve(token.issuer, token.subject)
        return self.search_for_account(account_id, request)

    def search_for_account(
        self, account_id: uuid.UUID, request: SearchRequest
    ) -> SearchResponse:
        """Search for an already-authorized account.

        Used by the internal (MCP) path, where the account comes from a verified
        internal context instead of a user bearer token.
        """
        warnings: list[SearchWarning] = []
        self._validate(request, warnings)
        query = (request.query or "").strip() or None
        keywords = (request.keywords or "").strip() or None
        if query is not None and len(query) > self._config.max_query_chars:
            query = query[: self._config.max_query_chars]
            warnings.append(
                SearchWarning(
                    code=_WARNING_QUERY_TRUNCATED,
                    message="query was truncated to the maximum length",
                    field_name="query",
                )
            )
        request_id = uuid.uuid4()

        environment = self._environments.resolve(account_id)
        fingerprint = request_fingerprint(
            replace(request, query=query, keywords=keywords),
            index_version=self._config.index_version,
        )

        with self._uow_factory(environment) as uow:
            scope = uow.source_account_ids()
            if request.filters.source_accounts:
                scope = scope & request.filters.source_accounts
            if not scope:
                return _empty(
                    request_id, environment, request.mode, warnings, fingerprint
                )

            profile = uow.active_profile()
            resolved = _resolve_filters(request.filters)
            if request.filters.thread_of is not None:
                thread_id = uow.resolve_thread(request.filters.thread_of, scope)
                if thread_id is None:
                    return _empty(
                        request_id, environment, request.mode, warnings, fingerprint
                    )
                resolved = replace(resolved, thread_id=thread_id)

            if request.strategy is SearchStrategy.LIST:
                return self._list(
                    request_id=request_id,
                    environment=environment,
                    request=request,
                    uow=uow,
                    scope=scope,
                    profile=profile,
                    filters=resolved,
                    fingerprint=fingerprint,
                    warnings=warnings,
                )

            return self._ranked(
                request_id=request_id,
                environment=environment,
                request=request,
                uow=uow,
                scope=scope,
                profile=profile,
                filters=resolved,
                query=query,
                keywords=keywords,
                fingerprint=fingerprint,
                warnings=warnings,
            )

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def _validate(self, request: SearchRequest, warnings: list[SearchWarning]) -> None:
        if request.limit < 1:
            raise InvalidSearchRequest("limit", "limit must be at least 1")
        if request.limit > self._config.max_limit:
            warnings.append(
                SearchWarning(
                    code=_WARNING_LIMIT_CLAMPED,
                    message=(
                        f"limit {request.limit} exceeds the maximum "
                        f"{self._config.max_limit}; using the maximum"
                    ),
                    field_name="limit",
                )
            )
        if (
            request.filters.date_from is not None
            and request.filters.date_before is not None
            and request.filters.date_from >= request.filters.date_before
        ):
            raise InvalidSearchRequest(
                "date_before", "date_before must be after date_from"
            )
        if request.strategy is SearchStrategy.LIST and not _has_filter(request.filters):
            raise InvalidSearchRequest(
                "filters",
                "a filter-only search needs at least one filter",
                "add a query, or narrow the search with a filter",
            )

    def _limit(self, requested: int) -> int:
        return min(requested, self._config.max_limit)

    # ------------------------------------------------------------------
    # List (filter-only) path
    # ------------------------------------------------------------------

    def _list(
        self,
        *,
        request_id: uuid.UUID,
        environment: DataEnvironment,
        request: SearchRequest,
        uow: RetrievalUnitOfWork,
        scope: frozenset[uuid.UUID],
        profile: ActiveProfile | None,
        filters: ResolvedFilters,
        fingerprint: str,
        warnings: list[SearchWarning],
    ) -> SearchResponse:
        limit = self._limit(request.limit)
        if profile is None:
            warnings.append(_index_unavailable())
            return _empty(
                request_id, environment, SearchMode.LEXICAL, warnings, fingerprint
            )
        sort = request.sort or SortOrder.DATE_DESC
        if sort is SortOrder.RELEVANCE:
            sort = SortOrder.DATE_DESC
            warnings.append(
                SearchWarning(
                    code=_WARNING_MODE_DEGRADED,
                    message="relevance sort is not meaningful for a listing",
                )
            )
        keyset: tuple[datetime, uuid.UUID] | None = None
        if request.cursor:
            cursor = decode(request.cursor, fingerprint=fingerprint, kind="list")
            if cursor.sent_at is not None and cursor.resource_id is not None:
                keyset = (cursor.sent_at, cursor.resource_id)
        listed = uow.list_messages(
            filters=filters,
            source_account_ids=scope,
            profile=profile,
            sort=sort,
            limit=limit + 1,
            keyset=keyset,
        )
        page_meta = listed.items[:limit]
        results = tuple(
            _to_evidence(meta, score=None, view=request.view, config=self._config)
            for meta in page_meta
        )
        next_cursor = None
        if len(listed.items) > limit and page_meta:
            last = page_meta[-1]
            if last.sent_at is not None:
                next_cursor = encode(
                    Cursor(
                        kind="list",
                        fingerprint=fingerprint,
                        sent_at=last.sent_at,
                        resource_id=last.resource_id,
                    )
                )
        return SearchResponse(
            request_id=request_id,
            environment_id=environment.id,
            mode_effective=SearchMode.LEXICAL,
            results=results,
            applied_filters=filters.applied(),
            warnings=tuple(warnings),
            next_cursor=next_cursor,
            total_estimate=listed.total,
        )

    # ------------------------------------------------------------------
    # Ranked path
    # ------------------------------------------------------------------

    def _ranked(
        self,
        *,
        request_id: uuid.UUID,
        environment: DataEnvironment,
        request: SearchRequest,
        uow: RetrievalUnitOfWork,
        scope: frozenset[uuid.UUID],
        profile: ActiveProfile | None,
        filters: ResolvedFilters,
        query: str | None,
        keywords: str | None,
        fingerprint: str,
        warnings: list[SearchWarning],
    ) -> SearchResponse:
        if profile is None:
            warnings.append(_index_unavailable())
            return _empty(request_id, environment, request.mode, warnings, fingerprint)

        lexical_text = keywords or query
        semantic_text = query or keywords
        semantic_available = self._semantic_available(profile)

        lexical_hits: tuple[RetrievalHit, ...] | None = None
        semantic_hits: tuple[RetrievalHit, ...] | None = None
        mode_effective = request.mode

        want_lexical = request.mode in (SearchMode.LEXICAL, SearchMode.HYBRID)
        want_semantic = request.mode in (SearchMode.SEMANTIC, SearchMode.HYBRID)

        if want_semantic and not semantic_available:
            warnings.append(
                SearchWarning(
                    code=_WARNING_MODE_DEGRADED,
                    message="semantic retrieval unavailable; results are lexical-only",
                )
            )
            want_semantic = False
            want_lexical = True

        if want_lexical and lexical_text:
            lexical_hits = uow.lexical(
                query=lexical_text,
                filters=filters,
                source_account_ids=scope,
                profile=profile,
                limit=self._config.lexical_k,
            )

        if want_semantic and semantic_text:
            try:
                embedder = self._embedder
                if embedder is None:
                    raise RuntimeError("no query embedder configured")
                vector = embedder.embed_query(semantic_text)
                semantic_hits = uow.semantic(
                    vector=vector,
                    dimensions=embedder.dimensions,
                    filters=filters,
                    source_account_ids=scope,
                    profile=profile,
                    limit=self._config.semantic_k,
                )
            except Exception:
                warnings.append(
                    SearchWarning(
                        code=_WARNING_MODE_DEGRADED,
                        message=("semantic retrieval failed; results are lexical-only"),
                    )
                )
                semantic_hits = None
                want_semantic = False
                if lexical_hits is None and lexical_text:
                    lexical_hits = uow.lexical(
                        query=lexical_text,
                        filters=filters,
                        source_account_ids=scope,
                        profile=profile,
                        limit=self._config.lexical_k,
                    )

        if lexical_hits is None and semantic_hits is None:
            return _empty(
                request_id, environment, mode_effective, warnings, fingerprint
            )

        if lexical_hits is not None and semantic_hits is not None:
            mode_effective = SearchMode.HYBRID
        elif semantic_hits is not None:
            mode_effective = SearchMode.SEMANTIC
        else:
            mode_effective = SearchMode.LEXICAL

        candidates = fuse(
            lexical_hits,
            semantic_hits,
            rrf_k=self._config.rrf_k,
            lexical_weight=self._config.lexical_weight,
            semantic_weight=self._config.semantic_weight,
            max_chunks_per_item=self._config.max_chunks_per_item,
            fused_k=self._config.fused_k,
        )
        if not candidates:
            return _empty(
                request_id, environment, mode_effective, warnings, fingerprint
            )

        rerank_head = self._config.rerank_k if self._reranker is not None else 0
        head_size = min(len(candidates), max(self._config.window_k, rerank_head))
        head = candidates[:head_size]
        metadata = uow.hydrate(
            chunk_ids=tuple(candidate.chunk_id for candidate in head),
            source_account_ids=scope,
            include_trash_spam=filters.include_trash_spam,
        )
        available = [candidate for candidate in head if candidate.chunk_id in metadata]
        score_by_chunk: dict[uuid.UUID, float] = {}
        ordered_candidates = available

        if self._reranker is not None and available:
            rerank_query = semantic_text or lexical_text or ""
            passages = tuple(
                _truncate_passage(
                    metadata[candidate.chunk_id].text,
                    self._config.rerank_max_input_tokens,
                )
                for candidate in available
            )
            try:
                scores = self._reranker.rerank(rerank_query, passages)
            except Exception:
                warnings.append(
                    SearchWarning(
                        code=_WARNING_RERANK_SKIPPED,
                        message="reranking unavailable; returning fused order",
                    )
                )
            else:
                if len(scores) != len(available):
                    warnings.append(
                        SearchWarning(
                            code=_WARNING_RERANK_SKIPPED,
                            message=(
                                "reranker returned an invalid number of scores; "
                                "returning fused order"
                            ),
                        )
                    )
                else:
                    pairs = sorted(
                        zip(available, scores, strict=True),
                        key=lambda pair: (-pair[1], pair[0].fused_rank),
                    )
                    ordered_candidates = [pair[0] for pair in pairs]
                    score_by_chunk = {pair[0].chunk_id: pair[1] for pair in pairs}

        window = ordered_candidates[: self._config.window_k]
        if not window:
            return _empty(
                request_id, environment, mode_effective, warnings, fingerprint
            )

        ordered = [
            _to_evidence(
                metadata[candidate.chunk_id],
                score=score_by_chunk.get(candidate.chunk_id, candidate.fused_score),
                view=request.view,
                config=self._config,
            )
            for candidate in window
        ]
        grouped = _group(ordered, request.group_by)
        if request.sort in (SortOrder.DATE_DESC, SortOrder.DATE_ASC):
            reverse = request.sort is SortOrder.DATE_DESC
            grouped = tuple(
                sorted(
                    grouped,
                    key=lambda item: (
                        item.sent_at is not None,
                        item.sent_at or datetime.min,
                    ),
                    reverse=reverse,
                )
            )

        offset = 0
        if request.cursor:
            cursor = decode(request.cursor, fingerprint=fingerprint, kind="ranked")
            offset = cursor.offset

        page = grouped[offset : offset + self._limit(request.limit)]
        next_offset = offset + len(page)
        next_cursor = None
        if next_offset < len(grouped):
            next_cursor = encode(
                Cursor(
                    kind="ranked",
                    fingerprint=fingerprint,
                    offset=next_offset,
                )
            )
        return SearchResponse(
            request_id=request_id,
            environment_id=environment.id,
            mode_effective=mode_effective,
            results=page,
            applied_filters=filters.applied(),
            warnings=tuple(warnings),
            next_cursor=next_cursor,
            total_estimate=None,
        )

    def _semantic_available(self, profile: ActiveProfile) -> bool:
        embedder = self._embedder
        if embedder is None:
            return False
        if embedder.model_id != self._config.embedding_model_id:
            return False
        if embedder.dimensions != self._config.embedding_dimensions:
            return False
        if profile.model_name is not None and profile.model_name != embedder.model_id:
            return False
        if profile.dimensions is not None and profile.dimensions != embedder.dimensions:
            return False
        return True


def _truncate_passage(text: str, max_tokens: int) -> str:
    max_chars = max(1, max_tokens) * 4
    if len(text) <= max_chars:
        return text
    return text[:max_chars]


def _has_filter(filters: SearchFilters) -> bool:
    return bool(
        filters.sender
        or filters.recipient
        or filters.participant
        or filters.date_from
        or filters.date_before
        or filters.has_attachment is not None
        or filters.thread_of is not None
        or filters.source_accounts
        or filters.include_trash_spam
    )


def _normalize(values: frozenset[str]) -> frozenset[str]:
    normalized = {value.strip().lower() for value in values if value and value.strip()}
    return frozenset(normalized)


def _resolve_filters(filters: SearchFilters) -> ResolvedFilters:
    return ResolvedFilters(
        senders=_normalize(filters.sender),
        recipients=_normalize(filters.recipient),
        participants=_normalize(filters.participant),
        date_from=filters.date_from,
        date_before=filters.date_before,
        has_attachment=filters.has_attachment,
        include_trash_spam=filters.include_trash_spam,
    )


def _to_evidence(
    meta: EvidenceMeta,
    *,
    score: float | None,
    view: ResultView,
    config: SearchConfig,
) -> Evidence:
    text = meta.text if view is ResultView.FULL else None
    snippet = (
        make_snippet(meta.text, config.snippet_max_chars)
        if view is not ResultView.METADATA
        else None
    )
    return Evidence(
        resource_id=meta.resource_id,
        chunk_id=meta.chunk_id,
        thread_id=meta.thread_id,
        source_account_id=meta.source_account_id,
        subject=meta.subject,
        sender=meta.sender,
        recipients=meta.recipients,
        sent_at=meta.sent_at,
        matched_in="attachment" if meta.chunk_kind == "attachment" else "body",
        chunk_kind=meta.chunk_kind,
        seq=meta.seq,
        score=score,
        snippet=snippet,
        text=text,
    )


def _group(evidence: list[Evidence], group_by: GroupBy) -> tuple[Evidence, ...]:
    seen: set[object] = set()
    grouped: list[Evidence] = []
    for item in evidence:
        key: object
        if group_by is GroupBy.THREAD and item.thread_id is not None:
            key = ("thread", item.thread_id)
        else:
            key = ("item", item.resource_id)
        if key in seen:
            continue
        seen.add(key)
        grouped.append(item)
    return tuple(grouped)


def _index_unavailable() -> SearchWarning:
    return SearchWarning(
        code=_WARNING_INDEX_UNAVAILABLE,
        message="no active index profile is available for this environment",
    )


def _empty(
    request_id: uuid.UUID,
    environment: DataEnvironment,
    mode: SearchMode,
    warnings: list[SearchWarning],
    fingerprint: str,
) -> SearchResponse:
    del fingerprint
    return SearchResponse(
        request_id=request_id,
        environment_id=environment.id,
        mode_effective=mode,
        results=(),
        applied_filters={},
        warnings=tuple(warnings),
        next_cursor=None,
        total_estimate=None,
    )
