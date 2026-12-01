"""Provider-neutral HTML structure consumed by the text normaliser."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class HtmlBlock:
    kind: str  # 'body' | 'quote' | 'signature'
    text: str
    start: int
    end: int
    quote_depth: int = 0
    attribution: str | None = None


@dataclass(frozen=True, slots=True)
class HtmlDocument:
    text: str
    blocks: tuple[HtmlBlock, ...]
    has_quote_structure: bool
