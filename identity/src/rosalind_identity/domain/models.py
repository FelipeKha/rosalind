"""Framework-free identity values.

Nothing here mentions Keycloak, JWT libraries, SQLAlchemy or HTTP. Adapters map
their technology-specific values into these contracts.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import StrEnum

__all__ = [
    "Account",
    "AccountStatus",
    "Principal",
    "ResolvedEnvironment",
    "ResolvedMailEnvironment",
    "ServiceCredential",
    "SourceCredential",
    "VerifiedToken",
]


class AccountStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DELETED = "deleted"


@dataclass(frozen=True, slots=True)
class VerifiedToken:
    """A token whose signature, issuer, audience and lifetime were validated."""

    issuer: str
    subject: str
    client_id: str | None = None
    scopes: frozenset[str] = field(default_factory=frozenset)
    audiences: tuple[str, ...] = ()
    preferred_username: str | None = None
    email: str | None = None
    #: Keycloak session identifier when present. Used to distinguish individual
    #: connector connections from the same OAuth client.
    session_id: str | None = None


@dataclass(frozen=True, slots=True)
class Account:
    """A Rosalind product account, keyed by an immutable internal id."""

    account_id: uuid.UUID
    status: AccountStatus = AccountStatus.ACTIVE


@dataclass(frozen=True, slots=True)
class Principal:
    """The authenticated caller after account resolution."""

    account_id: uuid.UUID
    issuer: str
    subject: str
    client_id: str | None = None
    scopes: frozenset[str] = field(default_factory=frozenset)
    mail_address: str | None = None
    session_id: str | None = None


@dataclass(frozen=True, slots=True)
class ServiceCredential:
    """A least-privilege database role for one service in one environment.

    The password lives in the secret store; only the role name and an opaque
    reference are returned here.
    """

    role_name: str
    secret_ref: str


@dataclass(frozen=True, slots=True)
class SourceCredential:
    """A per-source-account JMAP credential reference.

    ``mailbox_address`` is the Stalwart account name used for HTTP Basic;
    ``secret_ref`` points at the app password in the secret store.
    """

    mailbox_address: str
    secret_ref: str


@dataclass(frozen=True, slots=True)
class ResolvedEnvironment:
    """A user's personal data environment.

    ``database_locator`` and ``secret_ref`` are internal references. Secrets are
    resolved by trusted server-side code and never returned to clients.
    """

    environment_id: uuid.UUID
    deployment_type: str
    database_locator: str
    secret_ref: str


@dataclass(frozen=True, slots=True)
class ResolvedMailEnvironment:
    """A user's routable, isolated mail environment (one Stalwart pod).

    ``private_endpoint`` is a cluster-internal address. It must never be
    returned to a browser; the gateway proxies to it server-side.
    """

    environment_id: uuid.UUID
    private_endpoint: str
    status: str
