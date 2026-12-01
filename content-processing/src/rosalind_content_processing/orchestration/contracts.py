"""Workflow/activity contracts (identifiers and hashes only)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ProcessEmailInput:
    environment_id: uuid.UUID
    resource_id: uuid.UUID
    source_generation: int
    source_content_hash: str | None


@dataclass(frozen=True, slots=True)
class ProcessActivityOutcome:
    status: str
    extracted_content_hash: str | None = None
    attachment_count: int = 0


@dataclass(frozen=True, slots=True)
class DispatchOutboxInput:
    environment_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class PurgeEmailInput:
    environment_id: uuid.UUID
    resource_id: uuid.UUID
    source_generation: int
    reason: str
