"""Internal retrieval API used by the MCP connector.

Every route requires a validated workload token plus the signed internal
context. The account always comes from that context, never from the request
body. The external MCP user token is never accepted here.
"""

from __future__ import annotations

import time
import uuid
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, status
from rosalind_contracts import SCOPE_EMAIL_READ, SCOPE_EMAIL_SEARCH

from rosalind_retrieval.adapters.inbound.http.deps import (
    InternalContextDep,
    get_email_content_service,
    get_search_service,
    get_settings,
    require_scope,
)
from rosalind_retrieval.adapters.inbound.http.mapping import (
    email_content_model,
    response_model,
    to_domain,
)
from rosalind_retrieval.adapters.inbound.http.schemas import (
    EmailContentModel,
    SearchRequestModel,
    SearchResponseModel,
)
from rosalind_retrieval.application.email import EmailContentService
from rosalind_retrieval.application.search import SearchService
from rosalind_retrieval.audit import record_audit

router = APIRouter(prefix="/internal/v1", tags=["internal"])


@router.post("/emails/search", response_model=SearchResponseModel)
def search_emails(
    body: SearchRequestModel,
    context: InternalContextDep,
    service: Annotated[SearchService, Depends(get_search_service)],
) -> SearchResponseModel:
    require_scope(context, SCOPE_EMAIL_SEARCH)
    tz = ZoneInfo(get_settings().default_timezone)
    started = time.monotonic()
    response = service.search_for_account(context.account_uuid, to_domain(body, tz))
    record_audit(
        "retrieval.email_search",
        request_id=context.request_id,
        account_id=context.account_id,
        connection_id=context.connection_id,
        oauth_client_id=context.oauth_client_id,
        tool="search_emails",
        scope=SCOPE_EMAIL_SEARCH,
        decision="allow",
        resource_ids=(item.resource_id for item in response.results),
        result_count=len(response.results),
        latency_ms=_elapsed_ms(started),
    )
    return response_model(response)


@router.get("/emails/{resource_id}", response_model=EmailContentModel)
def get_email(
    resource_id: uuid.UUID,
    context: InternalContextDep,
    service: Annotated[EmailContentService, Depends(get_email_content_service)],
) -> EmailContentModel:
    require_scope(context, SCOPE_EMAIL_READ)
    started = time.monotonic()
    content = service.get_email(context.account_uuid, resource_id)
    if content is None:
        record_audit(
            "retrieval.email_get",
            request_id=context.request_id,
            account_id=context.account_id,
            connection_id=context.connection_id,
            oauth_client_id=context.oauth_client_id,
            tool="get_email",
            scope=SCOPE_EMAIL_READ,
            decision="deny",
            resource_ids=(resource_id,),
            latency_ms=_elapsed_ms(started),
            failure_category="not_found",
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Email not found"
        )
    record_audit(
        "retrieval.email_get",
        request_id=context.request_id,
        account_id=context.account_id,
        connection_id=context.connection_id,
        oauth_client_id=context.oauth_client_id,
        tool="get_email",
        scope=SCOPE_EMAIL_READ,
        decision="allow",
        resource_ids=(resource_id,),
        result_count=1,
        latency_ms=_elapsed_ms(started),
    )
    return email_content_model(content)


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
