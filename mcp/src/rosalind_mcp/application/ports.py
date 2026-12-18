"""Ports the MCP application depends on."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Protocol

from rosalind_identity import Account, VerifiedToken

from rosalind_mcp.domain.connector import ConnectorContext, ConnectorGrant

__all__ = [
    "AccountResolver",
    "AssertionSigner",
    "ConnectorGateway",
    "ConnectorGrantStore",
    "InternalRetrievalClient",
    "RetrievalError",
    "RetrievalForbidden",
    "RetrievalUnauthorized",
    "RetrievalUnavailable",
    "SearchInput",
    "TokenVerifier",
    "VerifiedToken",
    "WorkloadTokenProvider",
]


class ConnectorGateway(Protocol):
    def search_emails(
        self, token: VerifiedToken, request: SearchInput, *, request_id: uuid.UUID
    ) -> dict[str, object]: ...

    def get_email(
        self, token: VerifiedToken, resource_id: uuid.UUID, *, request_id: uuid.UUID
    ) -> dict[str, object] | None: ...


class RetrievalError(Exception):
    """Base class for internal retrieval call failures."""


class RetrievalUnauthorized(RetrievalError):
    """The internal API could not authenticate the workload request."""


class RetrievalForbidden(RetrievalError):
    """The internal API rejected the request due to authorization."""


class RetrievalUnavailable(RetrievalError):
    """The internal API could not be reached or returned a server error."""


@dataclass(frozen=True, slots=True)
class SearchInput:
    filters: dict[str, object] = field(default_factory=dict)
    query: str | None = None
    keywords: str | None = None
    limit: int = 10
    cursor: str | None = None
    view: str = "snippet"
    mode: str = "hybrid"


class TokenVerifier(Protocol):
    def verify(self, token: str) -> VerifiedToken | None: ...


class AccountResolver(Protocol):
    def resolve_or_provision(
        self, issuer: str, subject: str, mail_address: str | None = None
    ) -> Account: ...


class ConnectorGrantStore(Protocol):
    def activate(
        self,
        *,
        connection_id: uuid.UUID,
        account_id: uuid.UUID,
        keycloak_subject: str,
        oauth_client_id: str,
        scopes: frozenset[str],
    ) -> ConnectorGrant:
        """Create or refresh an active grant; never reactivate a revoked one."""

    def get_active(
        self, connection_id: uuid.UUID, account_id: uuid.UUID
    ) -> ConnectorGrant | None: ...


class AssertionSigner(Protocol):
    def sign(self, context: ConnectorContext, *, request_id: uuid.UUID) -> str: ...


class WorkloadTokenProvider(Protocol):
    def get_token(self) -> str: ...


class InternalRetrievalClient(Protocol):
    def search(
        self, context: ConnectorContext, request: SearchInput, *, request_id: uuid.UUID
    ) -> dict[str, object]: ...

    def get_email(
        self,
        context: ConnectorContext,
        resource_id: uuid.UUID,
        *,
        request_id: uuid.UUID,
    ) -> dict[str, object] | None: ...
