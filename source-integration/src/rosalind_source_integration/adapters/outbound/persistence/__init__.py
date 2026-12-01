"""Persistence adapter for the per-user ``source`` schema."""

from __future__ import annotations

from rosalind_source_integration.adapters.outbound.persistence.base import (
    Base,
    utcnow,
)
from rosalind_source_integration.adapters.outbound.persistence.models import (
    DeletionTombstone,
    Email,
    EmailMailbox,
    Mailbox,
    OutboxEvent,
    SourceAccount,
    SourceSyncState,
)
from rosalind_source_integration.adapters.outbound.persistence.repositories import (
    EmailRepository,
    EmailUpsert,
    MailboxRepository,
    OutboxRepository,
    SourceAccountRepository,
    SyncStateRepository,
)
from rosalind_source_integration.adapters.outbound.persistence.session import (
    create_session_factory,
)
from rosalind_source_integration.adapters.outbound.persistence.unit_of_work import (
    SourceUnitOfWork,
)

__all__ = [
    "Base",
    "DeletionTombstone",
    "Email",
    "EmailMailbox",
    "EmailRepository",
    "EmailUpsert",
    "Mailbox",
    "MailboxRepository",
    "OutboxEvent",
    "OutboxRepository",
    "SourceAccount",
    "SourceAccountRepository",
    "SourceSyncState",
    "SourceUnitOfWork",
    "SyncStateRepository",
    "create_session_factory",
    "utcnow",
]
