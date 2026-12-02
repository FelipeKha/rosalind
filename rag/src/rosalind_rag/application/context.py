"""Bounded context construction from retrieved evidence.

Token counts are conservative estimates (roughly four characters per token).
The exact tokenizer belongs to the generation model; the budget is a guard, not
a billing calculation.
"""

from __future__ import annotations

from collections.abc import Sequence

from rosalind_contracts import EvidenceItem

from rosalind_rag.domain.answer import ContextBlock, EvidenceBlock

__all__ = ["build_context", "estimate_tokens"]

_CHARS_PER_TOKEN = 4
_MAX_BLOCK_CHARS = 4000


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // _CHARS_PER_TOKEN)


def _block_text(item: EvidenceItem) -> str:
    text = (item.text or item.snippet or "").strip()
    if len(text) > _MAX_BLOCK_CHARS:
        text = text[:_MAX_BLOCK_CHARS].rstrip() + "…"
    return text


def build_context(
    evidence: Sequence[EvidenceItem],
    *,
    max_tokens: int,
) -> ContextBlock:
    """Render evidence blocks under a token budget, preserving rank order."""
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")

    blocks: list[EvidenceBlock] = []
    seen_chunks: set[str] = set()
    used = 0
    skipped = 0
    for item in evidence:
        if item.chunk_id in seen_chunks:
            continue
        text = _block_text(item)
        if not text:
            continue
        marker = f"E{len(blocks) + 1}"
        estimated = estimate_tokens(text) + 16
        if used + estimated > max_tokens:
            skipped += 1
            continue
        seen_chunks.add(item.chunk_id)
        used += estimated
        blocks.append(
            EvidenceBlock(
                marker=marker,
                resource_id=item.resource_id,
                chunk_id=item.chunk_id,
                thread_id=item.thread_id,
                subject=item.subject,
                sender=item.sender,
                sent_at=item.sent_at,
                text=text,
            )
        )

    return ContextBlock(
        blocks=tuple(blocks),
        skipped=skipped,
        estimated_tokens=used,
    )
