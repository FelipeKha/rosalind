"""Ingestion progress summary endpoint for the UI."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from rosalind_retrieval.adapters.inbound.http.deps import (
    VerifiedTokenDep,
    get_ingestion_status_service,
)
from rosalind_retrieval.adapters.inbound.http.schemas import IngestionStatusModel
from rosalind_retrieval.application.ingestion import IngestionStatusService

router = APIRouter(prefix="/v1", tags=["ingestion"])


@router.get("/ingestion/status", response_model=IngestionStatusModel)
def ingestion_status(
    token: VerifiedTokenDep,
    service: Annotated[IngestionStatusService, Depends(get_ingestion_status_service)],
) -> IngestionStatusModel:
    counts = service.status(token)
    return IngestionStatusModel(
        emails_captured=counts.emails_captured,
        contents_extracted=counts.contents_extracted,
        resources_indexed=counts.resources_indexed,
        chunks_indexed=counts.chunks_indexed,
    )
