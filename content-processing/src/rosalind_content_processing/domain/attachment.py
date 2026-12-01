"""Attachment extraction result value objects."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class AttachmentStatus(StrEnum):
    DONE = "done"
    EMPTY = "empty"
    NEEDS_OCR = "needs_ocr"
    UNSUPPORTED = "unsupported"
    TOO_LARGE = "too_large"
    ENCRYPTED = "encrypted"
    FAILED = "failed"
    REJECTED_LIMIT = "rejected_limit"


@dataclass(frozen=True, slots=True)
class AttachmentExtraction:
    status: AttachmentStatus
    text: str | None = None
    method: str | None = None
    page_count: int | None = None
    error: str | None = None
    truncated: bool = False
