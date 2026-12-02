from __future__ import annotations

import uuid

from rosalind_retrieval.application.fusion import fuse
from rosalind_retrieval.application.ports import RetrievalHit

RESOURCE_A = uuid.uuid4()
RESOURCE_B = uuid.uuid4()
RESOURCE_C = uuid.uuid4()
CHUNK_A = uuid.uuid4()
CHUNK_B = uuid.uuid4()
CHUNK_C = uuid.uuid4()


def _hit(
    chunk: uuid.UUID, resource: uuid.UUID, rank: int, score: float
) -> RetrievalHit:
    return RetrievalHit(chunk_id=chunk, resource_id=resource, rank=rank, score=score)


def test_rrf_prefers_a_chunk_found_by_both_branches() -> None:
    lexical = (
        _hit(CHUNK_A, RESOURCE_A, 1, 10.0),
        _hit(CHUNK_B, RESOURCE_B, 2, 8.0),
    )
    semantic = (
        _hit(CHUNK_B, RESOURCE_B, 1, 0.1),
        _hit(CHUNK_C, RESOURCE_C, 2, 0.2),
    )

    fused = fuse(
        lexical,
        semantic,
        rrf_k=60,
        lexical_weight=1.0,
        semantic_weight=1.0,
        max_chunks_per_item=2,
        fused_k=10,
    )

    assert [candidate.chunk_id for candidate in fused] == [
        CHUNK_B,
        CHUNK_A,
        CHUNK_C,
    ]
    assert fused[0].lexical_rank == 2
    assert fused[0].semantic_rank == 1


def test_per_resource_cap_is_applied() -> None:
    lexical = (
        _hit(CHUNK_A, RESOURCE_A, 1, 10.0),
        _hit(CHUNK_B, RESOURCE_A, 2, 9.0),
        _hit(CHUNK_C, RESOURCE_C, 3, 8.0),
    )

    fused = fuse(
        lexical,
        None,
        rrf_k=60,
        lexical_weight=1.0,
        semantic_weight=1.0,
        max_chunks_per_item=1,
        fused_k=10,
    )

    assert [candidate.chunk_id for candidate in fused] == [CHUNK_A, CHUNK_C]


def test_truncates_to_fused_k() -> None:
    lexical = tuple(_hit(uuid.uuid4(), uuid.uuid4(), rank, 1.0) for rank in range(1, 6))
    fused = fuse(
        lexical,
        None,
        rrf_k=60,
        lexical_weight=1.0,
        semantic_weight=1.0,
        max_chunks_per_item=2,
        fused_k=3,
    )
    assert len(fused) == 3
