"""Route resolution for the internal source-integration JMAP listener.

This path authenticates a **workload** (mTLS, enforced by the listener) that
presents a per-mailbox Stalwart app password over HTTP Basic. The route is
derived server-side from the mailbox address; the gateway does not validate the
app password (Stalwart does) and never accepts a user bearer token here.
"""

from __future__ import annotations

from typing import Protocol

from rosalind_identity import AccountStatus
from rosalind_identity.ports import AccountRepository, MailEnvironmentRepository

from rosalind_jmap_gateway.routing import Route

__all__ = [
    "ControlSourceRouteResolver",
    "SourceAuthError",
    "SourceRouteResolver",
]


class SourceAuthError(Exception):
    """The internal request is not a valid app-password connector request."""


class SourceRouteResolver(Protocol):
    def resolve(self, username: str, password: str) -> Route: ...


class ControlSourceRouteResolver:
    def __init__(
        self,
        *,
        accounts: AccountRepository,
        mail_environments: MailEnvironmentRepository,
    ) -> None:
        self._accounts = accounts
        self._mail_environments = mail_environments

    def resolve(self, username: str, password: str) -> Route:
        if not username or not password.startswith("app_"):
            raise SourceAuthError("expected a mailbox app password")
        account = self._accounts.resolve_by_mail_address(username)
        if account is None or account.status is not AccountStatus.ACTIVE:
            raise SourceAuthError("unknown or inactive mailbox")
        environment = self._mail_environments.resolve_ready(account.account_id)
        return Route(
            account_id=account.account_id,
            environment_id=environment.environment_id,
            endpoint=environment.private_endpoint,
        )
