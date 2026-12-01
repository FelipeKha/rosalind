"""Source mailbox (folder) metadata."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class SourceMailbox:
    source_object_id: str
    name: str
    parent_source_id: str | None = None
    role: str | None = None
    sort_order: int = 0
    total_emails: int | None = None
    unread_emails: int | None = None
    attributes: dict[str, object] = field(default_factory=dict)
