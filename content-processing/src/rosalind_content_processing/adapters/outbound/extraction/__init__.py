"""Extraction adapters."""

from __future__ import annotations

from rosalind_content_processing.adapters.outbound.extraction.attachments import (
    InProcessAttachmentExtractor,
    extract_blob,
)
from rosalind_content_processing.adapters.outbound.extraction.html import (
    SelectolaxHtmlParser,
)
from rosalind_content_processing.adapters.outbound.extraction.mime import (
    StdlibMimeParser,
)
from rosalind_content_processing.adapters.outbound.extraction.subprocess_extractor import (  # noqa: E501
    SubprocessAttachmentExtractor,
)

__all__ = [
    "InProcessAttachmentExtractor",
    "SelectolaxHtmlParser",
    "StdlibMimeParser",
    "SubprocessAttachmentExtractor",
    "extract_blob",
]
