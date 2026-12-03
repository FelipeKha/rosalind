"""FastAPI dependency that turns a bearer token into a Rosalind ``Principal``.

Routes must depend on :func:`require_principal` (directly or through a router /
app-level dependency). Public routes belong on an explicit allowlist, not in an
opt-in dependency that a new route can silently omit.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from rosalind_identity.application.authenticator import Authenticator
from rosalind_identity.domain.errors import AuthenticationError
from rosalind_identity.domain.models import Principal

__all__ = ["bearer_scheme", "require_principal"]

bearer_scheme = HTTPBearer(auto_error=False)

_UNAUTHORIZED_HEADERS = {"WWW-Authenticate": "Bearer"}


def require_principal(
    authenticator: Authenticator,
    *,
    scope: str | None = None,
) -> Callable[..., Principal]:
    """Build a dependency that authenticates the caller for one endpoint."""

    def dependency(
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(bearer_scheme)
        ],
    ) -> Principal:
        token = credentials.credentials if credentials is not None else None
        try:
            return authenticator.authenticate(token, required_scope=scope)
        except AuthenticationError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Could not validate credentials",
                headers=_UNAUTHORIZED_HEADERS,
            ) from exc

    return dependency
