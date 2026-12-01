"""Unit of work over the per-user ``source`` database.

One unit of work owns one SQLAlchemy session and one transaction. Callers are
expected to commit explicitly so the migration checkpoint, canonical rows and
outbox events can be committed together.
"""

from __future__ import annotations

from types import TracebackType
from typing import Self

from sqlalchemy.orm import Session, sessionmaker

from rosalind_source_integration.adapters.outbound.persistence.repositories import (
    EmailRepository,
    MailboxRepository,
    OutboxRepository,
    SourceAccountRepository,
    SyncStateRepository,
)


class SourceUnitOfWork:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.session = session_factory()
        self.accounts = SourceAccountRepository(self.session)
        self.sync_states = SyncStateRepository(self.session)
        self.mailboxes = MailboxRepository(self.session)
        self.emails = EmailRepository(self.session)
        self.outbox = OutboxRepository(self.session)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.session.close()

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()
