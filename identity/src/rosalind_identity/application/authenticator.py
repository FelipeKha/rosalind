"""Authenticate a bearer token and resolve the caller's account and environment.

This is the single use case shared by every compute-plane service. It never
trusts a client-supplied account or environment identifier as authorization:
the account comes from a validated ``(issuer, subject)`` and the environment
comes from the control-plane registry.
"""

from __future__ import annotations

import uuid

from rosalind_identity.domain.errors import (
    AuthenticationError,
    InactiveAccountError,
    InvalidTokenError,
    MissingScopeError,
)
from rosalind_identity.domain.models import (
    AccountStatus,
    Principal,
    ResolvedEnvironment,
)
from rosalind_identity.ports import (
    AccountRepository,
    EnvironmentRepository,
    TokenVerifier,
)

__all__ = ["Authenticator"]


class Authenticator:
    def __init__(
        self,
        *,
        verifier: TokenVerifier,
        accounts: AccountRepository,
        environments: EnvironmentRepository,
        dev_principal: Principal | None = None,
    ) -> None:
        self._verifier = verifier
        self._accounts = accounts
        self._environments = environments
        self._dev_principal = dev_principal

    def authenticate(
        self, token: str | None, *, required_scope: str | None = None
    ) -> Principal:
        """Return the authenticated principal or raise ``AuthenticationError``."""
        if self._dev_principal is not None:
            return self._dev_principal

        if not token:
            raise InvalidTokenError("missing bearer token")

        verified = self._verifier.verify(token)
        if verified is None:
            raise InvalidTokenError("token failed validation")

        if required_scope is not None and required_scope not in verified.scopes:
            raise MissingScopeError(f"required scope {required_scope!r} is missing")

        mail_address = verified.preferred_username or verified.email
        if mail_address is not None:
            mail_address = mail_address.strip().lower()
        account = self._accounts.resolve_or_provision(
            verified.issuer,
            verified.subject,
            mail_address=mail_address,
        )
        if account.status is not AccountStatus.ACTIVE:
            raise InactiveAccountError(f"account is {account.status.value}")

        return Principal(
            account_id=account.account_id,
            issuer=verified.issuer,
            subject=verified.subject,
            client_id=verified.client_id,
            scopes=verified.scopes,
            mail_address=mail_address,
            session_id=verified.session_id,
        )

    def resolve_environment(
        self,
        principal: Principal,
        requested_environment_id: uuid.UUID | None = None,
    ) -> ResolvedEnvironment:
        """Resolve an environment the principal's account is permitted to use."""
        try:
            return self._environments.resolve_for_account(
                principal.account_id, requested_environment_id
            )
        except AuthenticationError:
            raise
