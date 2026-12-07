"""Identity-plane errors.

All authentication failures collapse to :class:`AuthenticationError` so callers
never leak why a token or account was rejected.
"""

from __future__ import annotations

__all__ = [
    "AuthenticationError",
    "EnvironmentNotActiveError",
    "EnvironmentNotFoundError",
    "EnvironmentNotOwnedError",
    "InactiveAccountError",
    "InvalidTokenError",
    "MailEnvironmentNotFoundError",
    "MailEnvironmentNotReadyError",
    "MissingScopeError",
]


class AuthenticationError(Exception):
    """The caller could not be authenticated or is not permitted to proceed."""


class InvalidTokenError(AuthenticationError):
    """The bearer token is absent, malformed or failed validation."""


class MissingScopeError(AuthenticationError):
    """The token does not carry a scope required by the endpoint."""


class InactiveAccountError(AuthenticationError):
    """The resolved account is suspended or deleted."""


class EnvironmentNotFoundError(LookupError):
    """No environment is registered for the account."""


class EnvironmentNotOwnedError(PermissionError):
    """The account does not own the requested environment."""


class EnvironmentNotActiveError(RuntimeError):
    """The environment exists but is not accepting work."""


class MailEnvironmentNotFoundError(LookupError):
    """No mail environment is registered for the account."""


class MailEnvironmentNotReadyError(RuntimeError):
    """The mail environment exists but is not routable (not ``ready``)."""
