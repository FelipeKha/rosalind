"""Keycloak-specific token acquisition."""

from rosalind_identity.adapters.outbound.keycloak.token_client import (
    ClientCredentialsTokenProvider,
    ServiceTokenError,
)

__all__ = ["ClientCredentialsTokenProvider", "ServiceTokenError"]
