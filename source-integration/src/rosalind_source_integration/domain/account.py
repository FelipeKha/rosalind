"""A connected source account within one user's data environment."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class ConnectionStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    ERROR = "error"
    DISCONNECTED = "disconnected"


@dataclass(frozen=True)
class SourceAccount:
    id: uuid.UUID
    environment_id: uuid.UUID
    source_type: str
    account_name: str
    endpoint_reference: str
    credential_secret_ref: str
    provider_account_id: str | None
    connection_status: ConnectionStatus
    created_at: datetime
    updated_at: datetime
