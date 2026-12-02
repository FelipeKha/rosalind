"""Health endpoint (the only public route)."""

from __future__ import annotations

from fastapi import APIRouter

from rosalind_retrieval.config import settings

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "retrieval",
        "version": settings.retrieval_service_version,
    }
