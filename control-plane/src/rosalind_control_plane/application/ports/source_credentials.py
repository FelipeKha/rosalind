"""Provision the per-source-account JMAP app password.

The control plane owns the credential lifecycle. It creates a read-only
Stalwart app password for the user's mailbox, stores the secret in the secret
store, and records only the opaque reference. Compute workers never issue or
rotate credentials; they resolve the reference at activity time.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

__all__ = [
    "SourceCredentialError",
    "SourceCredentialProvisionSpec",
    "SourceCredentialProvisioner",
]


class SourceCredentialError(RuntimeError):
    """The source JMAP credential could not be provisioned."""


@dataclass(frozen=True, slots=True)
class SourceCredentialProvisionSpec:
    environment_id: uuid.UUID
    account_id: uuid.UUID
    network_name: str
    endpoint: str
    admin_username: str
    admin_password: str
    account_name: str
    domain: str


class SourceCredentialProvisioner(Protocol):
    def ensure(self, spec: SourceCredentialProvisionSpec) -> str:
        """Ensure a read-only app password exists; return its secret reference."""

    def revoke(self, *, environment_id: uuid.UUID, account_id: uuid.UUID) -> None:
        """Revoke the app password and delete its secret."""
