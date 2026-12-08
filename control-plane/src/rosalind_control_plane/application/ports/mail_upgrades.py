"""Port for finding ready environments that predate the SMTP edge.

Existing environments provisioned before the LMTP/smarthost configuration was
introduced have a ``ready`` status but no ``lmtp_host``. Reconciliation upgrades
them by recreating the container while preserving persistence.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

__all__ = [
    "MailUpgradeCandidate",
    "MailUpgradeRepository",
]


@dataclass(frozen=True, slots=True)
class MailUpgradeCandidate:
    environment_id: uuid.UUID
    issuer: str
    mail_address: str


class MailUpgradeRepository(Protocol):
    def list_pending(self, *, min_version: int) -> tuple[MailUpgradeCandidate, ...]:
        """Return ready environments whose rendered plan is out of date."""
