"""LLM connection status endpoint for the UI."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from rosalind_rag.adapters.inbound.http.deps import get_llm_status_provider
from rosalind_rag.adapters.inbound.http.schemas import LLMStatusModel
from rosalind_rag.application.ports import LLMStatusProvider

router = APIRouter(prefix="/v1", tags=["status"])


@router.get("/llm/status", response_model=LLMStatusModel)
def llm_status(
    provider: Annotated[LLMStatusProvider, Depends(get_llm_status_provider)],
) -> LLMStatusModel:
    status = provider.status()
    return LLMStatusModel(
        connected=status.connected,
        model=status.model,
        model_available=status.model_available,
        error_code=status.error_code,
    )
