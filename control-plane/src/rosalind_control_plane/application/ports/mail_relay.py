"""Port for per-environment SMTP submission credentials.

Each Stalwart environment authenticates to the shared Postfix egress with a
unique credential. The application layer receives the plaintext once so it can
hand it to the environment; the adapter stores only a salted verifier that the
egress SASL backend can check, and binds the identity to its sender addresses.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

__all__ = [
    "MailRelayCredentialStore",
    "RelayCredentials",
]


@dataclass(frozen=True, slots=True)
class RelayCredentials:
    username: str
    password: str


class MailRelayCredentialStore(Protocol):
    def ensure(self, *, environment_id: uuid.UUID) -> RelayCredentials:
        """Return usable credentials, rotating the verifier if absent."""

    def revoke(self, *, environment_id: uuid.UUID) -> None:
        """Disable the environment's submission credential."""
