"""Search endpoint: a thin transport adapter over ``SearchService``."""

from __future__ import annotations

from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends

from rosalind_retrieval.adapters.inbound.http.deps import (
    VerifiedTokenDep,
    get_search_service,
    get_settings,
)
from rosalind_retrieval.adapters.inbound.http.mapping import response_model, to_domain
from rosalind_retrieval.adapters.inbound.http.schemas import (
    SearchRequestModel,
    SearchResponseModel,
)
from rosalind_retrieval.application.search import SearchService

router = APIRouter(prefix="/v1", tags=["search"])


@router.post("/search", response_model=SearchResponseModel)
def search(
    body: SearchRequestModel,
    token: VerifiedTokenDep,
    service: Annotated[SearchService, Depends(get_search_service)],
) -> SearchResponseModel:
    tz = ZoneInfo(get_settings().default_timezone)
    return response_model(service.search(token, to_domain(body, tz)))
