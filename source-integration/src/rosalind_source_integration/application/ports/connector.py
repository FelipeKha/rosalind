"""Source connector port.

Adapters translate a provider's API and errors into these source-neutral
operations. The application layer never sees HTTP responses, JMAP JSON, or
provider error types.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Protocol

from rosalind_source_integration.domain import (
    EmailPage,
    SourceCapabilities,
    SourceChangePage,
    SourceEmail,
    SourceMailbox,
)


class RawMessageDownloader(Protocol):
    """The one capability raw capture needs from a source connector."""

    def download_raw_message(
        self, *, source_email_id: str, blob_id: str
    ) -> AsyncIterator[bytes]: ...


class SyncConnector(Protocol):
    """The capabilities the email sync use case needs from a connector."""

    async def get_mailboxes(self) -> Sequence[SourceMailbox]: ...

    async def get_email_state(self) -> str: ...

    async def list_emails(self, *, position: int, limit: int) -> EmailPage: ...

    async def get_emails(self, source_ids: Sequence[str]) -> Sequence[SourceEmail]: ...

    async def get_email_changes(self, since_state: str) -> SourceChangePage: ...


class SourceConnector(Protocol):
    async def discover(self) -> SourceCapabilities: ...

    async def get_mailboxes(self) -> Sequence[SourceMailbox]: ...

    async def get_mailbox_changes(self, since_state: str) -> SourceChangePage: ...

    async def get_email_state(self) -> str: ...

    async def list_emails(self, *, position: int, limit: int) -> EmailPage: ...

    async def get_emails(self, source_ids: Sequence[str]) -> Sequence[SourceEmail]: ...

    async def get_email_changes(self, since_state: str) -> SourceChangePage: ...

    def download_raw_message(
        self, *, source_email_id: str, blob_id: str
    ) -> AsyncIterator[bytes]: ...

    async def aclose(self) -> None: ...
