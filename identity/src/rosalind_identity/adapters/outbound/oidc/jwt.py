"""Validate OIDC bearer tokens locally against a trusted issuer's JWKS.

Keycloak is the first provider, but nothing here is Keycloak-specific: it uses
standard discovery-equivalent JWKS, asymmetric algorithms and OIDC claims. The
issuer must be configured explicitly; an incoming ``iss`` never triggers a
discovery fetch.
"""

from __future__ import annotations

import logging
from typing import Any

import jwt
from jwt import PyJWKClient, PyJWKClientError

from rosalind_identity.domain.models import VerifiedToken

__all__ = ["OIDCJWKSVerifier"]

_DEFAULT_ALGORITHMS = ("RS256",)
_ALLOWED = frozenset({"RS256", "RS384", "RS512", "ES256", "ES384", "ES512"})


def _as_audiences(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple)):
        return tuple(item for item in value if isinstance(item, str))
    return ()


def _as_scopes(value: Any) -> frozenset[str]:
    if not isinstance(value, str):
        return frozenset()
    return frozenset(part for part in value.split() if part)


class OIDCJWKSVerifier:
    """Validate tokens for one trusted issuer and one API audience."""

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        jwks_url: str | None = None,
        algorithms: tuple[str, ...] = _DEFAULT_ALGORITHMS,
        leeway_seconds: int = 30,
        jwks_client: Any | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        if not issuer:
            raise ValueError("issuer must not be empty")
        if not audience:
            raise ValueError("audience must not be empty")
        unsupported = set(algorithms) - _ALLOWED
        if unsupported:
            raise ValueError(f"unsupported signing algorithms: {unsupported}")

        self._issuer = issuer.rstrip("/")
        self._audience = audience
        self._algorithms = tuple(algorithms)
        self._leeway = leeway_seconds
        self._jwks = jwks_client or PyJWKClient(
            jwks_url or f"{self._issuer}/protocol/openid-connect/certs"
        )
        self._logger = logger or logging.getLogger("rosalind_identity.auth")

    def verify(self, token: str) -> VerifiedToken | None:
        try:
            signing_key = self._jwks.get_signing_key_from_jwt(token)
        except PyJWKClientError:
            self._logger.warning("jwks_lookup_failed")
            return None

        try:
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=self._algorithms,
                issuer=self._issuer,
                audience=self._audience,
                leeway=self._leeway,
                options={"require": ["iss", "sub", "exp", "aud"]},
            )
        except jwt.PyJWTError as exc:
            self._logger.warning(
                "jwt_validation_failed", extra={"reason": type(exc).__name__}
            )
            return None

        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject:
            return None

        client_id = claims.get("azp") or claims.get("client_id")
        preferred_username = claims.get("preferred_username")
        email = claims.get("email")
        session_id = claims.get("sid") or claims.get("session_state")
        return VerifiedToken(
            issuer=str(claims["iss"]),
            subject=subject,
            client_id=client_id if isinstance(client_id, str) else None,
            scopes=_as_scopes(claims.get("scope")),
            audiences=_as_audiences(claims.get("aud")),
            preferred_username=(
                preferred_username if isinstance(preferred_username, str) else None
            ),
            email=email if isinstance(email, str) else None,
            session_id=session_id if isinstance(session_id, str) else None,
        )
