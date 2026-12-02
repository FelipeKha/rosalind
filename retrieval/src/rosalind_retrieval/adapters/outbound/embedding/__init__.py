"""Query embedding adapters (must match the active indexing profile)."""

from __future__ import annotations

from rosalind_retrieval.application.ports import QueryEmbedder
from rosalind_retrieval.config import Settings

__all__ = ["build_embedder"]


def build_embedder(settings: Settings) -> QueryEmbedder | None:
    backend = settings.embedder_backend.strip().lower()
    if backend == "flagembedding":
        from rosalind_retrieval.adapters.outbound.embedding.flagembedding import (
            FlagEmbeddingQueryEmbedder,
        )

        return FlagEmbeddingQueryEmbedder(
            model_id=settings.embedding_model_id,
            dimensions=settings.embedding_dimensions,
            device=settings.embedder_device,
            use_fp16=settings.embedder_use_fp16,
            batch_size=settings.embedder_batch_size,
            max_length=settings.embedder_max_length,
        )
    if backend == "tei":
        from rosalind_retrieval.adapters.outbound.embedding.tei import (
            TeiQueryEmbedder,
        )

        if not settings.embedder_url:
            return None
        return TeiQueryEmbedder(
            url=settings.embedder_url,
            model_id=settings.embedding_model_id,
            dimensions=settings.embedding_dimensions,
        )
    return None
