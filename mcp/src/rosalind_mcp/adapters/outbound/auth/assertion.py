"""Mint the short-lived internal context assertion for internal retrieval."""

from __future__ import annotations

import time
import uuid
from pathlib import Path

import jwt
from rosalind_contracts import InternalContext

from rosalind_mcp.domain.connector import ConnectorContext

__all__ = ["InternalContextSigner"]


class InternalContextSigner:
    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        private_key_path: str,
        ttl_seconds: int = 60,
    ) -> None:
        if not issuer:
            raise ValueError("issuer must not be empty")
        if not audience:
            raise ValueError("audience must not be empty")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        self._issuer = issuer
        self._audience = audience
        self._private_key = Path(private_key_path).read_text(encoding="utf-8")
        self._ttl = ttl_seconds

    def sign(self, context: ConnectorContext, *, request_id: uuid.UUID) -> str:
        issued_at = int(time.time())
        internal = InternalContext(
            account_id=str(context.account_id),
            keycloak_subject=context.keycloak_subject,
            connection_id=str(context.connection_id),
            oauth_client_id=context.oauth_client_id,
            scopes=context.scopes,
            request_id=str(request_id),
            issued_at=issued_at,
            expires_at=issued_at + self._ttl,
        )
        claims = internal.to_claims()
        claims.update(
            {
                "iss": self._issuer,
                "aud": self._audience,
                "sub": str(context.account_id),
            }
        )
        return jwt.encode(claims, self._private_key, algorithm="RS256")
