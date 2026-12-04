"""Port for finding accounts that still need a mail environment."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

__all__ = ["SignupCandidate", "SignupRepository"]


@dataclass(frozen=True, slots=True)
class SignupCandidate:
    account_id: uuid.UUID
    issuer: str
    mail_address: str


class SignupRepository(Protocol):
    def list_unprovisioned(self) -> tuple[SignupCandidate, ...]:
        """Return active accounts with a chosen address but no live mail env."""
