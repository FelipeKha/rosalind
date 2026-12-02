"""Answer endpoint: retrieve evidence, generate, and return validated citations."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from rosalind_contracts import RetrievalFilters

from rosalind_rag.adapters.inbound.http.deps import (
    RawTokenDep,
    get_answer_service,
)
from rosalind_rag.adapters.inbound.http.schemas import (
    AnswerFiltersModel,
    AnswerRequestModel,
    AnswerResponseModel,
    CitationModel,
)
from rosalind_rag.application.answer import AnswerService
from rosalind_rag.domain.answer import AnswerRequest, AnswerResponse

router = APIRouter(prefix="/v1", tags=["answer"])


def _filters(filters: AnswerFiltersModel) -> RetrievalFilters:
    return RetrievalFilters(
        sender=tuple(filters.sender or ()),
        recipient=tuple(filters.recipient or ()),
        participant=tuple(filters.participant or ()),
        date_from=filters.date_from.isoformat() if filters.date_from else None,
        date_before=filters.date_before.isoformat() if filters.date_before else None,
        has_attachment=filters.has_attachment,
        thread_of=filters.thread_of,
        source_accounts=tuple(filters.source_accounts or ()),
        include_trash_spam=filters.include_trash_spam,
    )


def _response(result: AnswerResponse) -> AnswerResponseModel:
    return AnswerResponseModel(
        request_id=result.request_id,
        retrieval_request_id=result.retrieval_request_id,
        answer=result.answer,
        citations=[
            CitationModel(
                marker=citation.marker,
                resource_id=citation.resource_id,
                chunk_id=citation.chunk_id,
                thread_id=citation.thread_id,
                subject=citation.subject,
                sender=citation.sender,
                sent_at=citation.sent_at,
                quoted_text=citation.quoted_text,
            )
            for citation in result.citations
        ],
        insufficient_evidence=result.insufficient_evidence,
        warnings=list(result.warnings),
        model=result.model,
    )


@router.post("/answer", response_model=AnswerResponseModel)
def answer(
    body: AnswerRequestModel,
    token: RawTokenDep,
    service: Annotated[AnswerService, Depends(get_answer_service)],
) -> AnswerResponseModel:
    request = AnswerRequest(
        query=body.query,
        mode=body.mode,
        limit=body.limit,
        max_context_tokens=body.max_context_tokens,
        filters=_filters(body.filters),
    )
    return _response(service.answer(token, request))
