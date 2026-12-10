"""Connector scopes and the trusted internal request context.

The external AI client authenticates to the MCP resource with an OAuth token.
MCP then calls the internal retrieval API with a workload token plus a
short-lived, server-signed *internal context* assertion. This module defines the
scope names both layers enforce and the claim format of that assertion.

It is pure standard library, like the rest of ``rosalind_contracts``: values
carry identifiers and grants only, never credentials or personal content.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Self

from rosalind_contracts.events import ContractError

__all__ = [
    "INTERNAL_CONTEXT_HEADER",
    "INTERNAL_CONTEXT_VERSION",
    "SCOPE_EMAIL_READ",
    "SCOPE_EMAIL_SEARCH",
    "CONNECTOR_SCOPES",
    "InternalContext",
    "has_scope",
]

#: Header carrying the signed internal context assertion.
INTERNAL_CONTEXT_HEADER = "X-Rosalind-Internal-Context"

#: Version of the internal context claim format. Bump only for a breaking change.
INTERNAL_CONTEXT_VERSION = 1

SCOPE_EMAIL_SEARCH = "email:search"
SCOPE_EMAIL_READ = "email:read"

#: Scopes a connector grant may contain in this slice.
CONNECTOR_SCOPES = frozenset({SCOPE_EMAIL_SEARCH, SCOPE_EMAIL_READ})


def has_scope(scopes: frozenset[str] | set[str] | tuple[str, ...], scope: str) -> bool:
    """Return whether ``scope`` is present. Exact matches only."""
    return scope in scopes


@dataclass(frozen=True, slots=True)
class InternalContext:
    """Verified user/grant context passed from MCP to the internal API.

    Every field is derived server-side from a validated token and the connector
    grant. None of it may be copied from MCP tool arguments.
    """

    account_id: str
    keycloak_subject: str
    connection_id: str
    oauth_client_id: str
    scopes: frozenset[str]
    request_id: str
    issued_at: int
    expires_at: int

    def __post_init__(self) -> None:
        for name in ("account_id", "connection_id", "request_id"):
            _require_uuid(getattr(self, name), name)
        if not self.keycloak_subject:
            raise ContractError("'keycloak_subject' must be a non-empty string")
        if not self.oauth_client_id:
            raise ContractError("'oauth_client_id' must be a non-empty string")
        if self.expires_at <= self.issued_at:
            raise ContractError("'exp' must be after 'iat'")

    @property
    def account_uuid(self) -> uuid.UUID:
        return uuid.UUID(self.account_id)

    @property
    def connection_uuid(self) -> uuid.UUID:
        return uuid.UUID(self.connection_id)

    def has_scope(self, scope: str) -> bool:
        return has_scope(self.scopes, scope)

    def to_claims(self) -> dict[str, object]:
        return {
            "v": INTERNAL_CONTEXT_VERSION,
            "account_id": self.account_id,
            "keycloak_subject": self.keycloak_subject,
            "connection_id": self.connection_id,
            "oauth_client_id": self.oauth_client_id,
            "scopes": sorted(self.scopes),
            "request_id": self.request_id,
            "iat": self.issued_at,
            "exp": self.expires_at,
        }

    @classmethod
    def from_claims(cls, claims: Mapping[str, object]) -> Self:
        if claims.get("v") != INTERNAL_CONTEXT_VERSION:
            raise ContractError("unsupported internal context version")
        scopes = claims.get("scopes")
        if not isinstance(scopes, (list, tuple)):
            raise ContractError("'scopes' must be a list of strings")
        parsed_scopes: set[str] = set()
        for item in scopes:
            if not isinstance(item, str) or not item:
                raise ContractError("'scopes' must be a list of strings")
            parsed_scopes.add(item)
        unknown = parsed_scopes - CONNECTOR_SCOPES
        if unknown:
            raise ContractError(
                "internal context contains unknown scopes: "
                + ", ".join(sorted(unknown))
            )
        return cls(
            account_id=_require_str(claims, "account_id"),
            keycloak_subject=_require_str(claims, "keycloak_subject"),
            connection_id=_require_str(claims, "connection_id"),
            oauth_client_id=_require_str(claims, "oauth_client_id"),
            scopes=frozenset(parsed_scopes),
            request_id=_require_str(claims, "request_id"),
            issued_at=_require_int(claims, "iat"),
            expires_at=_require_int(claims, "exp"),
        )


def _require_str(claims: Mapping[str, object], key: str) -> str:
    value = claims.get(key)
    if not isinstance(value, str) or not value:
        raise ContractError(f"{key!r} must be a non-empty string")
    return value


def _require_int(claims: Mapping[str, object], key: str) -> int:
    value = claims.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ContractError(f"{key!r} must be an integer")
    return value


def _require_uuid(value: str, key: str) -> None:
    try:
        uuid.UUID(value)
    except (ValueError, TypeError) as exc:
        raise ContractError(f"{key!r} must be a UUID string") from exc
