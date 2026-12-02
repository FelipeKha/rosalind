"""Embedding protocols (re-exported from the application port)."""

from __future__ import annotations

from rosalind_indexing.application.ports.embedding import (
    Embedder,
    EmbeddingError,
    TransientEmbeddingError,
)

__all__ = ["Embedder", "EmbeddingError", "TransientEmbeddingError"]
