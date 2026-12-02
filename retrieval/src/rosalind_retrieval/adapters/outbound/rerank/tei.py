"""Text Embeddings Inference (TEI) cross-encoder reranker over HTTP."""

from __future__ import annotations

import httpx

from rosalind_retrieval.application.ports import RerankBackendError, RerankError

__all__ = ["TeiReranker"]


def _parse_scores(data: object, expected: int) -> list[tuple[int, float]]:
    if not isinstance(data, list):
        raise RerankError("reranker response is not a list")
    if len(data) != expected:
        raise RerankError(f"reranker returned {len(data)} scores, expected {expected}")
    seen: set[int] = set()
    pairs: list[tuple[int, float]] = []
    for item in data:
        if not isinstance(item, dict):
            raise RerankError("reranker returned a non-object element")
        index = item.get("index")
        score = item.get("score")
        if not isinstance(index, int) or not isinstance(score, (int, float)):
            raise RerankError("reranker returned an element missing index/score")
        if index < 0 or index >= expected or index in seen:
            raise RerankError("reranker returned an invalid index")
        seen.add(index)
        pairs.append((index, float(score)))
    return pairs


class TeiReranker:
    def __init__(
        self,
        *,
        version: str,
        url: str,
        timeout: float = 20.0,
        max_batch_size: int = 32,
        client: httpx.Client | None = None,
    ) -> None:
        if not url:
            raise ValueError("reranker url must not be empty")
        self._version = version
        self._url = url.rstrip("/")
        self._max_batch_size = max(1, max_batch_size)
        self._client = client or httpx.Client(timeout=timeout)

    @property
    def version(self) -> str:
        return self._version

    def rerank(self, query: str, passages: tuple[str, ...]) -> tuple[float, ...]:
        if not passages:
            return ()
        scores: list[float | None] = [None] * len(passages)
        for start in range(0, len(passages), self._max_batch_size):
            end = min(start + self._max_batch_size, len(passages))
            batch = passages[start:end]
            for local, score in self._run_batch(query, batch):
                scores[start + local] = score
        if any(score is None for score in scores):
            raise RerankError("reranker returned scores for a subset of passages")
        return tuple(float(score) for score in scores if score is not None)

    def _run_batch(self, query: str, batch: tuple[str, ...]) -> list[tuple[int, float]]:
        try:
            response = self._client.post(
                f"{self._url}/rerank",
                json={
                    "query": query,
                    "texts": list(batch),
                    "raw_scores": True,
                    "return_text": False,
                },
            )
        except httpx.HTTPError as exc:
            raise RerankBackendError("reranker is unreachable") from exc
        if response.status_code >= 400:
            raise RerankBackendError(f"reranker returned HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise RerankError("reranker returned invalid JSON") from exc
        return _parse_scores(payload, len(batch))

    def close(self) -> None:
        self._client.close()
