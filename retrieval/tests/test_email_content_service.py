from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import cast

from rosalind_retrieval.application.email import (
    EmailContentConfig,
    EmailContentService,
)
from rosalind_retrieval.application.ports import DataEnvironment, UnitOfWorkFactory
from rosalind_retrieval.domain.email import EmailAttachment, EmailContent

ACCOUNT_ID = uuid.uuid4()
ENVIRONMENT_ID = uuid.uuid4()
SOURCE_ACCOUNT_ID = uuid.uuid4()
RESOURCE_ID = uuid.uuid4()


class FakeEnvironments:
    def resolve(self, account_id: uuid.UUID) -> DataEnvironment:
        return DataEnvironment(id=ENVIRONMENT_ID, database_url="postgresql://fake")


class FakeUoW:
    def __init__(
        self,
        *,
        scope: frozenset[uuid.UUID] | None = None,
        content: EmailContent | None = None,
    ) -> None:
        self.scope = scope if scope is not None else frozenset({SOURCE_ACCOUNT_ID})
        self._content = content
        self.requested_max_chars: int | None = None

    def __enter__(self) -> FakeUoW:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        pass

    def source_account_ids(self) -> frozenset[uuid.UUID]:
        return self.scope

    def get_email(
        self,
        *,
        resource_id: uuid.UUID,
        source_account_ids: frozenset[uuid.UUID],
        max_chars: int,
    ) -> EmailContent | None:
        self.requested_max_chars = max_chars
        if self._content is None:
            return None
        return self._content


def _content() -> EmailContent:
    return EmailContent(
        resource_id=RESOURCE_ID,
        thread_id="thread-1",
        source_account_id=SOURCE_ACCOUNT_ID,
        subject="Invoice",
        sender="a@example.test",
        recipients=("b@example.test",),
        sent_at=datetime(2026, 1, 1, tzinfo=UTC),
        body_text="The invoice number is 123.",
        truncated=False,
        attachments=(
            EmailAttachment(
                filename="invoice.pdf",
                mime_type="application/pdf",
                size_bytes=1024,
                extraction_status="extracted",
            ),
        ),
    )


def _service(uow: FakeUoW) -> EmailContentService:
    return EmailContentService(
        config=EmailContentConfig(max_chars=500),
        environment_resolver=FakeEnvironments(),
        uow_factory=cast(UnitOfWorkFactory, lambda environment: uow),
    )


def test_get_email_returns_scoped_content() -> None:
    uow = FakeUoW(content=_content())
    content = _service(uow).get_email(ACCOUNT_ID, RESOURCE_ID)

    assert content is not None
    assert content.resource_id == RESOURCE_ID
    assert uow.requested_max_chars == 500


def test_empty_scope_returns_none() -> None:
    uow = FakeUoW(scope=frozenset(), content=_content())
    assert _service(uow).get_email(ACCOUNT_ID, RESOURCE_ID) is None


def test_missing_content_returns_none() -> None:
    uow = FakeUoW(content=None)
    assert _service(uow).get_email(ACCOUNT_ID, RESOURCE_ID) is None
