"""Citation parsing and validation.

The model may only cite markers that map to evidence we actually supplied. Any
unknown marker is ignored, so an invented citation can never reach the client.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from rosalind_rag.domain.answer import Citation, EvidenceBlock

__all__ = ["INSUFFICIENT_EVIDENCE", "parse_citations"]

INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"

_MARKER = re.compile(r"\[(E\d+)\]")
_QUOTE_CHARS = 240


def _quote(text: str) -> str:
    normalized = " ".join(text.split())
    if len(normalized) <= _QUOTE_CHARS:
        return normalized
    return normalized[:_QUOTE_CHARS].rstrip() + "…"


def parse_citations(
    answer: str, blocks: Sequence[EvidenceBlock]
) -> tuple[Citation, ...]:
    by_marker = {block.marker: block for block in blocks}
    seen: set[str] = set()
    citations: list[Citation] = []
    for match in _MARKER.finditer(answer):
        marker = match.group(1)
        if marker in seen:
            continue
        block = by_marker.get(marker)
        if block is None:
            continue
        seen.add(marker)
        citations.append(
            Citation(
                marker=marker,
                resource_id=block.resource_id,
                chunk_id=block.chunk_id,
                thread_id=block.thread_id,
                subject=block.subject,
                sender=block.sender,
                sent_at=block.sent_at,
                quoted_text=_quote(block.text),
            )
        )
    return tuple(citations)
