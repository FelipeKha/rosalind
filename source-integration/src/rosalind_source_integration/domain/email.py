"""Source email envelope and lifecycle value objects.

The envelope is a synchronised representation of provider metadata. The
service never parses MIME or interprets message content; raw message bytes are
captured separately as opaque objects.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class EmailSourceStatus(StrEnum):
    ACTIVE = "active"
    TRASHED = "trashed"
    DELETED = "deleted"
    SOURCE_UNAVAILABLE = "source_unavailable"


class CaptureStatus(StrEnum):
    NOT_REQUIRED = "not_required"
    PENDING = "pending"
    CAPTURED = "captured"
    FAILED = "failed"


@dataclass(frozen=True)
class SourceAddress:
    name: str | None
    email: str


@dataclass(frozen=True)
class SourceEmail:
    """Provider-independent email envelope.

    ``source_object_id`` is the provider's immutable object id (JMAP ``Email.id``)
    scoped to a source account; it is never an RFC ``Message-ID``.
    """

    source_object_id: str
    source_thread_id: str | None = None
    blob_id: str | None = None
    rfc_message_id: str | None = None
    mailbox_ids: frozenset[str] = frozenset()
    keywords: dict[str, bool] = field(default_factory=dict)
    received_at: datetime | None = None
    sent_at: datetime | None = None
    size: int | None = None
    has_attachment: bool = False
    subject: str | None = None
    sender: tuple[SourceAddress, ...] = ()
    from_: tuple[SourceAddress, ...] = ()
    to: tuple[SourceAddress, ...] = ()
    cc: tuple[SourceAddress, ...] = ()
    bcc: tuple[SourceAddress, ...] = ()
    reply_to: tuple[SourceAddress, ...] = ()
    in_reply_to: tuple[str, ...] = ()
    references: tuple[str, ...] = ()
    preview: str | None = None
