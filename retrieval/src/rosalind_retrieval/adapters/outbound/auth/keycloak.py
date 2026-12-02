"""Keycloak bearer-token verification (the only authentication authority)."""

from __future__ import annotations

import logging

import jwt
from jwt import PyJWKClient, PyJWKClientError

from rosalind_retrieval.application.ports import VerifiedToken

__all__ = ["KeycloakJwtVerifier"]

_ALGORITHMS = ["RS256"]


class KeycloakJwtVerifier:
    """Validate Keycloak-issued RS256 JWTs locally against the realm JWKS."""

    def __init__(self, *, url: str, realm: str, audience: str) -> None:
        realm_base = f"{url.rstrip('/')}/realms/{realm}"
        self._issuer = realm_base
        self._audience = audience
        self._jwks = PyJWKClient(f"{realm_base}/protocol/openid-connect/certs")
        self._logger = logging.getLogger("rosalind_retrieval.auth")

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
                algorithms=_ALGORITHMS,
                issuer=self._issuer,
                audience=self._audience,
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
        return VerifiedToken(
            issuer=str(claims.get("iss", self._issuer)),
            subject=subject,
            client_id=client_id if isinstance(client_id, str) else None,
        )
