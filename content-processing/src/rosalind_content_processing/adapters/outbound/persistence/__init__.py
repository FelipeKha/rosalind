"""Persistence adapter for the per-user ``content`` schema."""

from __future__ import annotations

from rosalind_content_processing.adapters.outbound.persistence.base import (
    Base,
    utcnow,
)
from rosalind_content_processing.adapters.outbound.persistence.models import (
    Attachment,
    ContentOutboxEvent,
    ExtractedContent,
    ExtractionError,
    ExtractionRun,
    ProcessingProfile,
    PurgeState,
)
from rosalind_content_processing.adapters.outbound.persistence.repositories import (
    ContentOutboxRepository,
    ContentUnitOfWork,
    EmailContextRepository,
    ExtractionRepository,
    ProfileRepository,
    PurgeRepository,
)
from rosalind_content_processing.adapters.outbound.persistence.session import (
    create_session_factory,
)

__all__ = [
    "Attachment",
    "Base",
    "ContentOutboxEvent",
    "ContentOutboxRepository",
    "ContentUnitOfWork",
    "EmailContextRepository",
    "ExtractedContent",
    "ExtractionError",
    "ExtractionRepository",
    "ExtractionRun",
    "ProcessingProfile",
    "ProfileRepository",
    "PurgeRepository",
    "PurgeState",
    "create_session_factory",
    "utcnow",
]
