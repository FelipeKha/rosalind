"""Workflow/activity payload contracts.

Workflow arguments carry only identifiers, generations, tokens, and object
references. Never message content, credentials, or embeddings.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class PingInput:
    message: str


@dataclass(frozen=True)
class PingResult:
    message: str


@dataclass(frozen=True)
class SourceAccountInput:
    environment_id: uuid.UUID
    # Rosalind account resolved from the verified token; used for ownership
    # checks, never as the provider source-account id.
    account_id: uuid.UUID
    poll_seconds: int = 300


@dataclass(frozen=True)
class EnsureSourceAccountInput:
    environment_id: uuid.UUID
    account_id: uuid.UUID


@dataclass(frozen=True)
class EnsureSourceAccountResult:
    source_account_id: uuid.UUID


@dataclass(frozen=True)
class InitialSyncInput:
    environment_id: uuid.UUID
    account_id: uuid.UUID
    source_account_id: uuid.UUID


@dataclass(frozen=True)
class IncrementalSyncInput:
    environment_id: uuid.UUID
    account_id: uuid.UUID
    source_account_id: uuid.UUID


@dataclass(frozen=True)
class CapturePendingInput:
    environment_id: uuid.UUID
    account_id: uuid.UUID
    source_account_id: uuid.UUID
    limit: int = 50


@dataclass(frozen=True)
class DispatchOutboxInput:
    environment_id: uuid.UUID
    account_id: uuid.UUID
    limit: int = 100
