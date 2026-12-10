"""Verify the short-lived internal context assertion minted by MCP.

The assertion is an RS256 JWT with a fixed issuer/audience and the claim format
defined by :class:`rosalind_contracts.InternalContext`. This adapter only
verifies; signing lives with the MCP workload.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import jwt
from rosalind_contracts import ContractError, InternalContext

__all__ = ["InternalAssertionError", "InternalAssertionVerifier"]

_ALGORITHMS = ("RS256",)
_REQUIRED_CLAIMS = ("iss", "aud", "iat", "exp")


class InternalAssertionError(Exception):
    """The internal context assertion is missing, invalid or expired."""


class InternalAssertionVerifier:
    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        public_key: str | None = None,
        public_key_path: str | None = None,
        leeway_seconds: int = 30,
        max_ttl_seconds: int = 120,
        logger: logging.Logger | None = None,
    ) -> None:
        if not issuer:
            raise ValueError("issuer must not be empty")
        if not audience:
            raise ValueError("audience must not be empty")
        if public_key is None and public_key_path:
            public_key = Path(public_key_path).read_text(encoding="utf-8")
        if not public_key:
            raise ValueError("an internal assertion public key is required")
        self._issuer = issuer.rstrip("/")
        self._audience = audience
        self._key = public_key
        self._leeway = leeway_seconds
        self._max_ttl = max(1, max_ttl_seconds)
        self._logger = logger or logging.getLogger("rosalind_retrieval.auth")

    def verify(self, token: str) -> InternalContext:
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                self._key,
                algorithms=_ALGORITHMS,
                issuer=self._issuer,
                audience=self._audience,
                leeway=self._leeway,
                options={"require": list(_REQUIRED_CLAIMS)},
            )
        except jwt.PyJWTError as exc:
            self._logger.warning(
                "internal_assertion_invalid", extra={"reason": type(exc).__name__}
            )
            raise InternalAssertionError(
                "internal assertion failed validation"
            ) from exc

        try:
            context = InternalContext.from_claims(claims)
        except ContractError as exc:
            self._logger.warning("internal_assertion_malformed")
            raise InternalAssertionError("internal assertion is malformed") from exc

        if context.expires_at - context.issued_at > self._max_ttl:
            raise InternalAssertionError("internal assertion lifetime is too long")
        return context
