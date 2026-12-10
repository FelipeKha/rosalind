"""Ports the identity application depends on.

Application code imports only these Protocols and the domain values. Concrete
OIDC, SQLAlchemy and Keycloak implementations live under ``adapters``.
"""

from __future__ import annotations

import uuid
from typing import Protocol

from rosalind_identity.domain.models import (
    Account,
    ResolvedEnvironment,
    ResolvedMailEnvironment,
    VerifiedToken,
)

__all__ = [
    "AccountRepository",
    "EnvironmentRepository",
    "MailEnvironmentRepository",
    "SecretProvider",
    "ServiceTokenProvider",
    "TokenVerifier",
]


class TokenVerifier(Protocol):
    def verify(self, token: str) -> VerifiedToken | None:
        """Return validated claims, or ``None`` if the token is not acceptable."""


class AccountRepository(Protocol):
    def resolve(self, issuer: str, subject: str) -> uuid.UUID:
        """Return an account id, provisioning one if the policy allows it."""

    def resolve_or_provision(
        self, issuer: str, subject: str, mail_address: str | None = None
    ) -> Account:
        """Return the account for a validated identity, creating it if absent."""

    def get(self, issuer: str, subject: str) -> Account | None:
        """Return the account for a validated identity without provisioning."""

    def resolve_by_mail_address(self, mail_address: str) -> Account | None:
        """Return the account with this provisioned mailbox, if any.

        Used only to route a trusted server-side connector request; never for
        account identification or merging.
        """


class EnvironmentRepository(Protocol):
    def resolve_for_account(
        self,
        account_id: uuid.UUID,
        requested_environment_id: uuid.UUID | None = None,
    ) -> ResolvedEnvironment:
        """Return an environment the account owns, or raise a domain error."""


class MailEnvironmentRepository(Protocol):
    def resolve_ready(self, account_id: uuid.UUID) -> ResolvedMailEnvironment:
        """Return the account's routable mail environment, or raise.

        Implementations must fail closed: missing, ambiguous or non-``ready``
        environments never resolve to a default or another user's environment.
        """


class SecretProvider(Protocol):
    def get_secret(self, reference: str) -> str:
        """Resolve a secret reference to its value for trusted server-side use."""


class ServiceTokenProvider(Protocol):
    def get_token(self) -> str:
        """Return a cached, valid service access token for this workload."""
