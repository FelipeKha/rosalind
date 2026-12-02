"""Health endpoint (the only public route)."""

from __future__ import annotations

from fastapi import APIRouter

from rosalind_rag.config import settings

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "rag",
        "version": settings.rag_service_version,
    }
