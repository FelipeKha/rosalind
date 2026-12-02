"""In-process BGE-M3 query embedder backed by FlagEmbedding.

The model is loaded lazily so starting the API never downloads weights. Dense
vectors are unit-normalized, matching how the indexing service stores them.
"""

from __future__ import annotations

import importlib.util
import math
from typing import Any

__all__ = ["FlagEmbeddingQueryEmbedder"]

_ALLOWED_DEVICES = ("auto", "mps", "cpu")


class FlagEmbeddingQueryEmbedder:
    def __init__(
        self,
        *,
        model_id: str,
        dimensions: int,
        device: str = "auto",
        use_fp16: bool = False,
        batch_size: int = 8,
        max_length: int = 512,
        model_class: Any = None,
    ) -> None:
        if device not in _ALLOWED_DEVICES:
            raise ValueError(f"unsupported embedder device {device!r}")
        self._model_id = model_id
        self._dimensions = dimensions
        self._device = device
        self._use_fp16 = use_fp16
        self._batch_size = max(1, batch_size)
        self._max_length = max(1, max_length)
        self._model_class = model_class
        self._model: Any = None
        self._resolved_device: str | None = None

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def embed_query(self, text: str) -> list[float]:
        self._ensure_loaded()
        result = self._model.encode(
            [text],
            batch_size=self._batch_size,
            max_length=self._max_length,
            return_dense=True,
            return_sparse=False,
            return_colbert_vecs=False,
        )
        dense = result["dense_vecs"]
        if dense is None or len(dense) != 1:
            raise RuntimeError("embedder returned an unexpected number of vectors")
        values = [float(value) for value in dense[0]]
        if len(values) != self._dimensions:
            raise RuntimeError(
                f"embedder returned {len(values)} dims, expected {self._dimensions}"
            )
        norm = math.sqrt(sum(value * value for value in values))
        if norm > 0:
            values = [value / norm for value in values]
        return values

    def _resolve_device(self) -> str:
        if self._resolved_device is None:
            if self._device != "auto":
                self._resolved_device = self._device
            else:
                import torch

                self._resolved_device = (
                    "mps" if torch.backends.mps.is_available() else "cpu"
                )
        return self._resolved_device

    def _ensure_loaded(self) -> None:
        if self._model is not None:
            return
        model_class = self._model_class
        if model_class is None:
            if importlib.util.find_spec("FlagEmbedding") is None:
                raise RuntimeError(
                    "FlagEmbedding is not installed; run `uv sync --group ml`"
                )
            import FlagEmbedding

            model_class = FlagEmbedding.BGEM3FlagModel
        self._model = model_class(
            self._model_id,
            use_fp16=self._use_fp16,
            devices=[self._resolve_device()],
            batch_size=self._batch_size,
            query_max_length=self._max_length,
            passage_max_length=self._max_length,
        )
