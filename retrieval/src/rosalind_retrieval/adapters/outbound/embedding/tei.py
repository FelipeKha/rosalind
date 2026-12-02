"""Text Embeddings Inference (TEI) query embedder over HTTP."""

from __future__ import annotations

import httpx

__all__ = ["TeiQueryEmbedder"]


class TeiQueryEmbedder:
    def __init__(
        self,
        *,
        url: str,
        model_id: str,
        dimensions: int,
        timeout: float = 30.0,
    ) -> None:
        if not url:
            raise ValueError("embedder url must not be empty")
        self._url = url.rstrip("/")
        self._model_id = model_id
        self._dimensions = dimensions
        self._client = httpx.Client(timeout=timeout)

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def embed_query(self, text: str) -> list[float]:
        response = self._client.post(
            f"{self._url}/embed",
            json={"inputs": [text], "truncate": False, "normalize": True},
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, list) or len(data) != 1:
            raise RuntimeError("embedder returned an unexpected response")
        values = [float(value) for value in data[0]]
        if len(values) != self._dimensions:
            raise RuntimeError(
                f"embedder returned {len(values)} dims, expected {self._dimensions}"
            )
        return values

    def close(self) -> None:
        self._client.close()
