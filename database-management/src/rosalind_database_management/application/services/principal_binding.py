"""Bind a validated Keycloak principal to a user's data environment.

Keycloak authenticates; the control plane only records which Rosalind account
and environment a principal may use. This service is idempotent and refuses to
silently reassign an environment that is already bound to a different account.
"""

from __future__ import annotations

import uuid

from rosalind_database_management.application.ports.principals import (
    PrincipalRegistry,
)

__all__ = ["PrincipalBindingError", "PrincipalBindingService"]


class PrincipalBindingError(ValueError):
    """The principal binding request is invalid or conflicts with existing state."""


class PrincipalBindingService:
    def __init__(self, registry: PrincipalRegistry) -> None:
        self._registry = registry

    def bind(
        self, *, environment_id: uuid.UUID, issuer: str, subject: str
    ) -> uuid.UUID:
        issuer = issuer.strip()
        subject = subject.strip()
        if not issuer:
            raise PrincipalBindingError("issuer must not be empty")
        if not subject:
            raise PrincipalBindingError("subject must not be empty")

        account_id = self._registry.resolve_or_create(issuer, subject)
        try:
            self._registry.bind_environment(environment_id, account_id)
        except LookupError as exc:
            raise PrincipalBindingError(
                f"environment {environment_id} does not exist"
            ) from exc
        except ValueError as exc:
            raise PrincipalBindingError(str(exc)) from exc
        return account_id
