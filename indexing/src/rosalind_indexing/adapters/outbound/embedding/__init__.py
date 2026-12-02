"""Embedding provider adapters."""

from __future__ import annotations

from rosalind_indexing.adapters.outbound.embedding.flagembedding import (
    FlagEmbeddingEmbedder,
)
from rosalind_indexing.adapters.outbound.embedding.tei import TeiEmbedder

__all__ = ["FlagEmbeddingEmbedder", "TeiEmbedder"]
