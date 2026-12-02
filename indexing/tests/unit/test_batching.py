from __future__ import annotations

from rosalind_indexing.domain.embedding import EmbeddingSpace, Vector
from rosalind_indexing.embeddings.batching import (
    embed_texts,
    token_batches,
    unique_texts,
)


class CharCounter:
    @property
    def version(self) -> str:
        return "char/1"

    def count(self, text: str) -> int:
        return len(text)

    def split_boundaries(self, text: str, max_tokens: int) -> list[int]:
        return [0, len(text)]


class FakeEmbedder:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self._space = EmbeddingSpace(
            name="fake",
            model_id="fake/model",
            revision="r1",
            dtype="float16",
            dimension=2,
            normalized=True,
            column="emb",
        )

    @property
    def space(self) -> EmbeddingSpace:
        return self._space

    @property
    def locality(self) -> str:
        return "local"

    @property
    def host(self) -> str:
        return "test"

    @property
    def device_class(self) -> str:
        return "cpu"

    def embed_documents(self, texts: list[str]) -> list[Vector]:
        self.calls.append(texts)
        return [[1.0, 0.0] for _ in texts]

    def embed_query(self, text: str) -> Vector:
        return [1.0, 0.0]

    def warmup(self) -> None:
        return None


def test_unique_texts_preserves_first_seen_order() -> None:
    assert unique_texts(["a", "b", "a", "c", "b"]) == ["a", "b", "c"]


def test_token_batches_respect_budget() -> None:
    batches = token_batches(["aaaa", "bbbb", "cc"], CharCounter(), 8)
    assert batches == [["aaaa", "bbbb"], ["cc"]]


def test_embed_texts_deduplicates_before_embedding() -> None:
    embedder = FakeEmbedder()
    vectors = embed_texts(embedder, ["a", "a", "b"], CharCounter(), batch_tokens=100)
    assert set(vectors) == {"a", "b"}
    assert embedder.calls == [["a", "b"]]
