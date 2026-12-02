"""In-process BGE cross-encoder reranker backed by FlagEmbedding.

Loaded lazily so startup never imports torch or downloads weights. Raw logits
are used (higher is better), matching the TEI adapter's ``raw_scores`` mode.
"""

from __future__ import annotations

import importlib.util
from typing import Any

from rosalind_retrieval.application.ports import RerankBackendError

__all__ = ["FlagEmbeddingReranker"]

_ALLOWED_DEVICES = ("auto", "mps", "cpu")


class FlagEmbeddingReranker:
    def __init__(
        self,
        *,
        version: str,
        model_id: str,
        device: str = "auto",
        use_fp16: bool = False,
        batch_size: int = 32,
        max_length: int = 512,
        model_class: Any = None,
    ) -> None:
        if not model_id:
            raise ValueError("model_id must not be empty")
        if device not in _ALLOWED_DEVICES:
            raise ValueError(f"unsupported reranker device {device!r}")
        self._version = version
        self._model_id = model_id
        self._device = device
        self._use_fp16 = use_fp16
        self._batch_size = max(1, batch_size)
        self._max_length = max(1, max_length)
        self._model_class = model_class
        self._model: Any = None
        self._resolved_device: str | None = None

    @property
    def version(self) -> str:
        return self._version

    def rerank(self, query: str, passages: tuple[str, ...]) -> tuple[float, ...]:
        if not passages:
            return ()
        self._ensure_loaded()
        pairs = [(query, passage) for passage in passages]
        try:
            scores = self._model.compute_score(pairs, normalize=False)
        except Exception as exc:
            raise RerankBackendError(f"in-process reranker failed: {exc}") from exc
        if isinstance(scores, (int, float)):
            values = [float(scores)]
        else:
            values = [float(score) for score in scores]
        if len(values) != len(passages):
            raise RerankBackendError("reranker returned an unexpected score count")
        return tuple(values)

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
                raise RerankBackendError(
                    "FlagEmbedding is not installed; run `uv sync --group ml`"
                )
            import FlagEmbedding

            model_class = FlagEmbedding.FlagReranker
        self._model = model_class(
            self._model_id,
            use_fp16=self._use_fp16,
            devices=[self._resolve_device()],
            batch_size=self._batch_size,
            max_length=self._max_length,
        )
