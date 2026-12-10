"""MCP SDK token verifier backed by the shared OIDC/JWKS verifier.

The MCP SDK requires an async verifier returning an ``AccessToken``. This adapter
does not parse claims itself; it delegates to the identity package and only
projects the validated claims the tools need.
"""

from __future__ import annotations

from mcp.server.auth.provider import AccessToken
from rosalind_identity.ports import TokenVerifier

__all__ = ["McpTokenVerifier"]


class McpTokenVerifier:
    def __init__(self, verifier: TokenVerifier) -> None:
        self._verifier = verifier

    async def verify_token(self, token: str) -> AccessToken | None:
        verified = self._verifier.verify(token)
        if verified is None:
            return None
        return AccessToken(
            token=token,
            client_id=verified.client_id or "unknown",
            scopes=sorted(verified.scopes),
            subject=verified.subject,
            claims={
                "iss": verified.issuer,
                "sid": verified.session_id,
                "session_state": verified.session_id,
                "preferred_username": verified.preferred_username,
                "email": verified.email,
                "scope": " ".join(sorted(verified.scopes)),
            },
        )
