"""Embedding provider port and value objects."""

from __future__ import annotations

from typing import Protocol

from rosalind_indexing.domain.embedding import EmbeddingSpace, Vector

__all__ = [
    "Embedder",
    "EmbeddingError",
    "EmbeddingSpace",
    "TransientEmbeddingError",
    "Vector",
]


class EmbeddingError(Exception):
    """The embedder could not produce a vector for the given input."""


class TransientEmbeddingError(EmbeddingError):
    """A retryable failure (timeout, 429, 5xx) that outlived its retries."""


class Embedder(Protocol):
    """Produces dense vectors for the configured space."""

    @property
    def space(self) -> EmbeddingSpace: ...

    @property
    def locality(self) -> str: ...

    @property
    def host(self) -> str: ...

    @property
    def device_class(self) -> str: ...

    def embed_documents(self, texts: list[str]) -> list[Vector]: ...

    def embed_query(self, text: str) -> Vector: ...

    def warmup(self) -> None: ...
