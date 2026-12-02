"""Search endpoint: a thin transport adapter over ``SearchService``."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends

from rosalind_retrieval.adapters.inbound.http.deps import (
    VerifiedTokenDep,
    get_search_service,
    get_settings,
)
from rosalind_retrieval.adapters.inbound.http.schemas import (
    EvidenceModel,
    SearchRequestModel,
    SearchResponseModel,
    WarningModel,
)
from rosalind_retrieval.application.search import SearchService
from rosalind_retrieval.domain.search import (
    Evidence,
    GroupBy,
    ResultView,
    SearchFilters,
    SearchMode,
    SearchRequest,
    SearchResponse,
    SortOrder,
)

router = APIRouter(prefix="/v1", tags=["search"])


def _bound(value: date | None, tz: ZoneInfo) -> datetime | None:
    if value is None:
        return None
    return datetime.combine(value, time.min, tzinfo=tz).astimezone(UTC)


def _to_domain(body: SearchRequestModel, tz: ZoneInfo) -> SearchRequest:
    filters = body.filters
    return SearchRequest(
        query=body.query,
        keywords=body.keywords,
        filters=SearchFilters(
            sender=frozenset(filters.sender or ()),
            recipient=frozenset(filters.recipient or ()),
            participant=frozenset(filters.participant or ()),
            date_from=_bound(filters.date_from, tz),
            date_before=_bound(filters.date_before, tz),
            has_attachment=filters.has_attachment,
            thread_of=filters.thread_of,
            source_accounts=frozenset(filters.source_accounts or ()),
            include_trash_spam=filters.include_trash_spam,
        ),
        sort=SortOrder(body.sort) if body.sort else None,
        group_by=GroupBy(body.group_by),
        view=ResultView(body.view),
        limit=body.limit,
        cursor=body.cursor,
        mode=SearchMode(body.mode),
    )


def _evidence(item: Evidence) -> EvidenceModel:
    return EvidenceModel(
        resource_id=item.resource_id,
        chunk_id=item.chunk_id,
        thread_id=item.thread_id,
        source_account_id=item.source_account_id,
        subject=item.subject,
        sender=item.sender,
        recipients=list(item.recipients),
        sent_at=item.sent_at,
        matched_in=item.matched_in,
        chunk_kind=item.chunk_kind,
        seq=item.seq,
        score=item.score,
        snippet=item.snippet,
        text=item.text,
    )


def _response(response: SearchResponse) -> SearchResponseModel:
    return SearchResponseModel(
        request_id=response.request_id,
        environment_id=response.environment_id,
        mode_effective=response.mode_effective.value,
        results=[_evidence(item) for item in response.results],
        applied_filters=response.applied_filters,
        warnings=[
            WarningModel(
                code=warning.code,
                message=warning.message,
                field_name=warning.field_name,
                suggestion=warning.suggestion,
            )
            for warning in response.warnings
        ],
        next_cursor=response.next_cursor,
        total_estimate=response.total_estimate,
    )


@router.post("/search", response_model=SearchResponseModel)
def search(
    body: SearchRequestModel,
    token: VerifiedTokenDep,
    service: Annotated[SearchService, Depends(get_search_service)],
) -> SearchResponseModel:
    tz = ZoneInfo(get_settings().default_timezone)
    return _response(service.search(token, _to_domain(body, tz)))
