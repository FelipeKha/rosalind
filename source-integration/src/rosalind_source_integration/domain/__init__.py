"""Source-neutral domain value objects.

Nothing in this package may import an adapter, HTTP client, SQLAlchemy, or
provider-specific (JMAP/Stalwart) type.
"""

from rosalind_source_integration.domain.account import (
    ConnectionStatus,
    SourceAccount,
)
from rosalind_source_integration.domain.capabilities import (
    EmailPage,
    SourceCapabilities,
)
from rosalind_source_integration.domain.change import SourceChangePage
from rosalind_source_integration.domain.email import (
    CaptureStatus,
    EmailSourceStatus,
    SourceAddress,
    SourceEmail,
)
from rosalind_source_integration.domain.events import OutboxEvent
from rosalind_source_integration.domain.mailbox import SourceMailbox

__all__ = [
    "CaptureStatus",
    "ConnectionStatus",
    "EmailPage",
    "EmailSourceStatus",
    "OutboxEvent",
    "SourceAccount",
    "SourceAddress",
    "SourceCapabilities",
    "SourceChangePage",
    "SourceEmail",
    "SourceMailbox",
]
