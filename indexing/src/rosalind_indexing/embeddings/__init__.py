"""Embedding batching and provider protocols."""

from __future__ import annotations

from rosalind_indexing.embeddings.batching import embed_texts, token_batches
from rosalind_indexing.embeddings.protocols import Embedder

__all__ = ["Embedder", "embed_texts", "token_batches"]
