"""Pure values for retrieving one email's content."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

__all__ = ["EmailAttachment", "EmailContent"]


@dataclass(frozen=True, slots=True)
class EmailAttachment:
    filename: str | None
    mime_type: str | None
    size_bytes: int | None
    extraction_status: str


@dataclass(frozen=True, slots=True)
class EmailContent:
    """One email's bounded content plus citation-friendly metadata."""

    resource_id: uuid.UUID
    thread_id: str | None
    source_account_id: uuid.UUID
    subject: str | None
    sender: str
    recipients: tuple[str, ...]
    sent_at: datetime | None
    body_text: str
    truncated: bool
    attachments: tuple[EmailAttachment, ...] = ()
    warnings: tuple[str, ...] = field(default_factory=tuple)
