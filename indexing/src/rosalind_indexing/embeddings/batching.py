"""Bounded, de-duplicated embedding batches."""

from __future__ import annotations

from rosalind_indexing.application.ports.embedding import Embedder
from rosalind_indexing.domain.embedding import Vector
from rosalind_indexing.domain.tokens import TokenCounter


def unique_texts(texts: list[str]) -> list[str]:
    """Preserve order while removing duplicates."""
    seen: set[str] = set()
    ordered: list[str] = []
    for text in texts:
        if text in seen:
            continue
        seen.add(text)
        ordered.append(text)
    return ordered


def token_batches(
    texts: list[str], counter: TokenCounter, batch_tokens: int
) -> list[list[str]]:
    """Pack unique texts into batches bounded by a token budget."""
    batches: list[list[str]] = []
    current: list[str] = []
    current_tokens = 0
    for text in texts:
        tokens = counter.count(text)
        if current and current_tokens + tokens > batch_tokens:
            batches.append(current)
            current = []
            current_tokens = 0
        current.append(text)
        current_tokens += tokens
    if current:
        batches.append(current)
    return batches


def embed_texts(
    embedder: Embedder,
    texts: list[str],
    counter: TokenCounter,
    *,
    batch_tokens: int,
) -> dict[str, Vector]:
    """Embed unique texts in bounded batches, returning ``text -> vector``."""
    vectors: dict[str, Vector] = {}
    for batch in token_batches(unique_texts(texts), counter, batch_tokens):
        for text, vector in zip(batch, embedder.embed_documents(batch), strict=True):
            vectors[text] = vector
    return vectors
