"""Reciprocal-rank fusion of lexical and semantic candidates (pure)."""

from __future__ import annotations

import uuid

from rosalind_retrieval.application.ports import RetrievalHit
from rosalind_retrieval.domain.search import Candidate

__all__ = ["fuse"]


def _merge(
    lexical: tuple[RetrievalHit, ...] | None,
    semantic: tuple[RetrievalHit, ...] | None,
) -> dict[uuid.UUID, dict[str, object]]:
    merged: dict[uuid.UUID, dict[str, object]] = {}
    if lexical is not None:
        for hit in lexical:
            merged[hit.chunk_id] = {
                "resource_id": hit.resource_id,
                "lexical_rank": hit.rank,
                "lexical_score": hit.score,
                "semantic_rank": None,
                "semantic_distance": None,
            }
    if semantic is not None:
        for hit in semantic:
            existing = merged.get(hit.chunk_id)
            if existing is None:
                merged[hit.chunk_id] = {
                    "resource_id": hit.resource_id,
                    "lexical_rank": None,
                    "lexical_score": None,
                    "semantic_rank": hit.rank,
                    "semantic_distance": hit.distance,
                }
                continue
            if existing["resource_id"] != hit.resource_id:
                raise ValueError(
                    f"chunk {hit.chunk_id} has inconsistent resource_id across branches"
                )
            existing["semantic_rank"] = hit.rank
            existing["semantic_distance"] = hit.distance
    return merged


def fuse(
    lexical: tuple[RetrievalHit, ...] | None,
    semantic: tuple[RetrievalHit, ...] | None,
    *,
    rrf_k: int,
    lexical_weight: float,
    semantic_weight: float,
    max_chunks_per_item: int,
    fused_k: int,
) -> tuple[Candidate, ...]:
    """Merge, score, sort, cap per resource, and truncate to ``fused_k``."""
    if lexical is None and semantic is None:
        raise ValueError("at least one retrieval branch is required")

    merged = _merge(lexical, semantic)
    scored: list[tuple[float, int, int, uuid.UUID, dict[str, object]]] = []
    for chunk_id, entry in merged.items():
        module = 0.0
        lexical_rank = entry["lexical_rank"]
        semantic_rank = entry["semantic_rank"]
        if isinstance(lexical_rank, int):
            module += lexical_weight / (rrf_k + lexical_rank)
        if isinstance(semantic_rank, int):
            module += semantic_weight / (rrf_k + semantic_rank)
        branch_count = int(isinstance(lexical_rank, int)) + int(
            isinstance(semantic_rank, int)
        )
        ranks = [
            rank for rank in (lexical_rank, semantic_rank) if isinstance(rank, int)
        ]
        best_rank = min(ranks) if ranks else 1
        scored.append((-module, -branch_count, best_rank, chunk_id, entry))

    scored.sort(key=lambda item: item[:4])

    kept: list[tuple[float, int, int, uuid.UUID, dict[str, object]]] = []
    per_resource: dict[uuid.UUID, int] = {}
    for item in scored:
        resource_id = item[4]["resource_id"]
        if not isinstance(resource_id, uuid.UUID):
            raise ValueError("merged candidate has no resource_id")
        count = per_resource.get(resource_id, 0)
        if count >= max_chunks_per_item:
            continue
        per_resource[resource_id] = count + 1
        kept.append(item)
        if len(kept) >= fused_k:
            break

    candidates: list[Candidate] = []
    for position, item in enumerate(kept, start=1):
        entry = item[4]
        candidates.append(
            Candidate(
                chunk_id=item[3],
                resource_id=entry["resource_id"],  # type: ignore[arg-type]
                fused_rank=position,
                fused_score=-item[0],
                lexical_rank=entry["lexical_rank"],  # type: ignore[arg-type]
                lexical_score=entry["lexical_score"],  # type: ignore[arg-type]
                semantic_rank=entry["semantic_rank"],  # type: ignore[arg-type]
                semantic_distance=entry["semantic_distance"],  # type: ignore[arg-type]
            )
        )
    return tuple(candidates)
