"""Email synchronisation use cases.

The service translates source changes into canonical ``source`` rows, mailbox
membership and durable outbox events. It advances the checkpoint only in the
same transaction as the changes it represents. Newly created or content-changed
emails are marked ``pending`` so a capture worker can durably capture them.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from rosalind_contracts import EmailDestroyed, EventType

from rosalind_source_integration.application.ports.connector import SyncConnector
from rosalind_source_integration.application.ports.unit_of_work import UnitOfWork
from rosalind_source_integration.domain import SourceChangePage, SourceEmail

_EMAIL = "Email"


class SyncStateMissing(RuntimeError):
    """No checkpoint exists; run an initial sync first."""


@dataclass(frozen=True, slots=True)
class SyncOutcome:
    created: int = 0
    updated: int = 0
    destroyed: int = 0
    mailbox_count: int = 0


class EmailSyncService:
    def __init__(self, *, page_limit: int = 100) -> None:
        self._page_limit = max(1, page_limit)

    async def initial_sync(
        self,
        uow: UnitOfWork,
        connector: SyncConnector,
        *,
        account_id: uuid.UUID,
        environment_id: uuid.UUID,
    ) -> SyncOutcome:
        existing = uow.sync_states.get(account_id, _EMAIL)
        if (
            existing is not None
            and existing.state_token is not None
            and existing.initial_sync_status == "completed"
        ):
            return SyncOutcome()

        mailboxes = list(await connector.get_mailboxes())
        uow.mailboxes.upsert_many(account_id, mailboxes)

        base_state = await connector.get_email_state()
        position = 0
        created = 0
        updated = 0

        while True:
            page = await connector.list_emails(
                position=position, limit=self._page_limit
            )
            if not page.source_ids:
                break
            emails = await connector.get_emails(page.source_ids)
            page_created, page_updated = self._apply_emails(uow, account_id, emails)
            created += page_created
            updated += page_updated
            position += len(page.source_ids)
            uow.commit()
            if len(page.source_ids) < self._page_limit:
                break

        uow.sync_states.upsert(
            source_account_id=account_id,
            object_type=_EMAIL,
            state_token=base_state,
            initial_sync_status="running",
            last_successful_sync_at=datetime.now(UTC),
        )
        uow.commit()

        # Drain changes that occurred during enumeration.
        drained = await self.sync_email_changes(
            uow, connector, account_id=account_id, environment_id=environment_id
        )
        uow.sync_states.upsert(
            source_account_id=account_id,
            object_type=_EMAIL,
            initial_sync_status="completed",
        )
        uow.commit()

        return SyncOutcome(
            created=created + drained.created,
            updated=updated + drained.updated,
            destroyed=drained.destroyed,
            mailbox_count=len(mailboxes),
        )

    async def sync_email_changes(
        self,
        uow: UnitOfWork,
        connector: SyncConnector,
        *,
        account_id: uuid.UUID,
        environment_id: uuid.UUID,
    ) -> SyncOutcome:
        state = uow.sync_states.get(account_id, _EMAIL)
        if state is None or state.state_token is None:
            raise SyncStateMissing(f"no email checkpoint for account {account_id}")

        created = 0
        updated = 0
        destroyed = 0
        cursor = state.state_token

        while True:
            page = await connector.get_email_changes(cursor)
            page_created, page_updated = await self._apply_page(
                uow, connector, account_id, page
            )
            created += page_created
            updated += page_updated
            destroyed += self._apply_destroyed(
                uow, page, account_id=account_id, environment_id=environment_id
            )

            uow.sync_states.upsert(
                source_account_id=account_id,
                object_type=_EMAIL,
                state_token=page.new_state,
                last_successful_sync_at=datetime.now(UTC),
            )
            uow.commit()
            cursor = page.new_state
            if not page.has_more_changes:
                break

        return SyncOutcome(created=created, updated=updated, destroyed=destroyed)

    async def _apply_page(
        self,
        uow: UnitOfWork,
        connector: SyncConnector,
        account_id: uuid.UUID,
        page: SourceChangePage,
    ) -> tuple[int, int]:
        ids = list(page.created) + list(page.updated)
        if not ids:
            return 0, 0
        emails = await connector.get_emails(ids)
        return self._apply_emails(uow, account_id, emails)

    def _apply_emails(
        self,
        uow: UnitOfWork,
        account_id: uuid.UUID,
        emails: Sequence[SourceEmail],
    ) -> tuple[int, int]:
        if not emails:
            return 0, 0
        wanted_mailboxes: set[str] = set()
        for email in emails:
            wanted_mailboxes.update(email.mailbox_ids)
        mailbox_map = uow.mailboxes.by_source_ids(account_id, wanted_mailboxes)

        created = 0
        updated = 0
        for email in emails:
            result = uow.emails.upsert_envelope(
                account_id, email, content_fingerprint=email.blob_id
            )
            internal_mailboxes = [
                mailbox_map[source_id]
                for source_id in email.mailbox_ids
                if source_id in mailbox_map
            ]
            uow.emails.replace_mailboxes(result.id, internal_mailboxes)
            if result.created:
                created += 1
            else:
                updated += 1
        return created, updated

    def _apply_destroyed(
        self,
        uow: UnitOfWork,
        page: SourceChangePage,
        *,
        account_id: uuid.UUID,
        environment_id: uuid.UUID,
    ) -> int:
        destroyed = 0
        for source_id in page.destroyed:
            internal_id = uow.emails.internal_id_for(account_id, source_id)
            if internal_id is None:
                continue
            generation = uow.emails.mark_destroyed(internal_id, reason="destroyed")
            payload = EmailDestroyed(
                source_object_id=source_id,
                source_generation=generation,
                reason="destroyed",
            ).to_dict()
            payload.update(
                {
                    "environment_id": str(environment_id),
                    "source_account_id": str(account_id),
                    "resource_id": str(internal_id),
                }
            )
            uow.outbox.enqueue(
                event_type=EventType.SOURCE_EMAIL_DESTROYED.value,
                aggregate_type="email",
                aggregate_id=internal_id,
                aggregate_generation=generation,
                payload=payload,
            )
            destroyed += 1
        return destroyed
