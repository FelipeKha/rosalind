"""Identity-bound route resolution.

The gateway never accepts a client-supplied environment id, hostname or tenant
header as an authorization decision. The route is derived only from a validated
token: ``(issuer, subject) -> account -> ready mail environment``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

from rosalind_identity.application.authenticator import Authenticator
from rosalind_identity.ports import MailEnvironmentRepository

__all__ = ["DefaultMailRouteResolver", "MailRouteResolver", "Route"]


@dataclass(frozen=True, slots=True)
class Route:
    account_id: uuid.UUID
    environment_id: uuid.UUID
    endpoint: str


class MailRouteResolver(Protocol):
    def resolve(self, token: str | None) -> Route:
        """Return the caller's route or raise an identity/routing error."""


class DefaultMailRouteResolver:
    def __init__(
        self,
        *,
        authenticator: Authenticator,
        mail_environments: MailEnvironmentRepository,
    ) -> None:
        self._authenticator = authenticator
        self._mail_environments = mail_environments

    def resolve(self, token: str | None) -> Route:
        principal = self._authenticator.authenticate(token)
        environment = self._mail_environments.resolve_ready(principal.account_id)
        return Route(
            account_id=principal.account_id,
            environment_id=environment.environment_id,
            endpoint=environment.private_endpoint,
        )
