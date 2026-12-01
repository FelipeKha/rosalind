"""Extraction adapters."""

from __future__ import annotations

from rosalind_content_processing.adapters.outbound.extraction.html import (
    SelectolaxHtmlParser,
)
from rosalind_content_processing.adapters.outbound.extraction.mime import (
    StdlibMimeParser,
)

__all__ = ["SelectolaxHtmlParser", "StdlibMimeParser"]
