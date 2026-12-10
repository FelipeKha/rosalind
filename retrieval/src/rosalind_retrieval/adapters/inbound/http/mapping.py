"""Transport mapping between Pydantic models and retrieval domain values."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from rosalind_retrieval.adapters.inbound.http.schemas import (
    EmailAttachmentModel,
    EmailContentModel,
    EvidenceModel,
    SearchRequestModel,
    SearchResponseModel,
    WarningModel,
)
from rosalind_retrieval.domain.email import EmailContent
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

__all__ = ["email_content_model", "evidence_model", "response_model", "to_domain"]


def _bound(value: date | None, tz: ZoneInfo) -> datetime | None:
    if value is None:
        return None
    return datetime.combine(value, time.min, tzinfo=tz).astimezone(UTC)


def to_domain(body: SearchRequestModel, tz: ZoneInfo) -> SearchRequest:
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


def evidence_model(item: Evidence) -> EvidenceModel:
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


def response_model(response: SearchResponse) -> SearchResponseModel:
    return SearchResponseModel(
        request_id=response.request_id,
        environment_id=response.environment_id,
        mode_effective=response.mode_effective.value,
        results=[evidence_model(item) for item in response.results],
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


def email_content_model(content: EmailContent) -> EmailContentModel:
    return EmailContentModel(
        resource_id=content.resource_id,
        thread_id=content.thread_id,
        source_account_id=content.source_account_id,
        subject=content.subject,
        sender=content.sender,
        recipients=list(content.recipients),
        sent_at=content.sent_at,
        body_text=content.body_text,
        truncated=content.truncated,
        attachments=[
            EmailAttachmentModel(
                filename=attachment.filename,
                mime_type=attachment.mime_type,
                size_bytes=attachment.size_bytes,
                extraction_status=attachment.extraction_status,
            )
            for attachment in content.attachments
        ],
        warnings=list(content.warnings),
    )
