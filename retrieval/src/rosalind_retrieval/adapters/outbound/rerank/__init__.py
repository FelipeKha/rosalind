"""Optional cross-encoder reranker adapters."""

from __future__ import annotations

from rosalind_retrieval.application.ports import Reranker
from rosalind_retrieval.config import Settings

__all__ = ["build_reranker"]


def build_reranker(settings: Settings) -> Reranker | None:
    if not settings.reranker:
        return None
    backend = settings.reranker_backend.strip().lower()
    if backend == "flagembedding":
        from rosalind_retrieval.adapters.outbound.rerank.flagembedding import (
            FlagEmbeddingReranker,
        )

        return FlagEmbeddingReranker(
            version=settings.reranker,
            model_id=settings.reranker_model,
            device=settings.reranker_device,
            use_fp16=settings.reranker_use_fp16,
            batch_size=settings.reranker_batch_size,
            max_length=settings.reranker_max_length,
        )
    if backend == "tei":
        from rosalind_retrieval.adapters.outbound.rerank.tei import TeiReranker

        if not settings.reranker_url:
            return None
        return TeiReranker(
            version=settings.reranker,
            url=settings.reranker_url,
            max_batch_size=settings.reranker_batch_size,
        )
    return None
