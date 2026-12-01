"""Attachment text extraction port.

Implementations must never raise for malformed input: every failure maps to an
``AttachmentStatus``. They must also enforce size and time limits.
"""

from __future__ import annotations

from typing import Protocol

from rosalind_content_processing.domain.attachment import AttachmentExtraction


class AttachmentExtractor(Protocol):
    def extract(
        self,
        *,
        data: bytes,
        filename: str | None,
        declared_mime: str | None,
        detected_mime: str | None,
    ) -> AttachmentExtraction: ...
