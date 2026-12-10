"""Rosalind shared identity plane.

Keycloak authenticates; this package only validates tokens, maps the validated
``(issuer, subject)`` to a Rosalind account and resolves that account's
environment. It contains no Keycloak-specific claims in its domain layer.
"""

from rosalind_identity.domain.errors import (
    AuthenticationError,
    EnvironmentNotActiveError,
    EnvironmentNotFoundError,
    EnvironmentNotOwnedError,
    InactiveAccountError,
    InvalidTokenError,
    MailEnvironmentNotFoundError,
    MailEnvironmentNotReadyError,
    MissingScopeError,
)
from rosalind_identity.domain.models import (
    Account,
    AccountStatus,
    Principal,
    ResolvedEnvironment,
    ResolvedMailEnvironment,
    ServiceCredential,
    SourceCredential,
    VerifiedToken,
)

__all__ = [
    "Account",
    "AccountStatus",
    "AuthenticationError",
    "EnvironmentNotActiveError",
    "EnvironmentNotFoundError",
    "EnvironmentNotOwnedError",
    "InactiveAccountError",
    "InvalidTokenError",
    "MailEnvironmentNotFoundError",
    "MailEnvironmentNotReadyError",
    "MissingScopeError",
    "Principal",
    "ResolvedEnvironment",
    "ResolvedMailEnvironment",
    "ServiceCredential",
    "SourceCredential",
    "VerifiedToken",
]
