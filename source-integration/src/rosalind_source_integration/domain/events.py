"""Durable outbox event envelope.

Events identify a change only. They must never contain subjects, addresses,
bodies, raw MIME, attachment bytes, or embeddings.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class OutboxEvent:
    id: uuid.UUID
    event_type: str
    aggregate_type: str
    aggregate_id: uuid.UUID
    aggregate_generation: int | None
    payload: dict[str, Any] = field(default_factory=dict)
    created_at: datetime | None = None
    published_at: datetime | None = None
    attempt_count: int = 0
    last_error: str | None = None
