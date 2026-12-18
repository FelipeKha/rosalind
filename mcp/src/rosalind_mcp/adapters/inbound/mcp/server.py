"""MCP tool definitions and server construction.

Tools are thin adapters over :class:`ConnectorService`. They never accept a
tenant, environment, account id or SQL. The account is always resolved from the
validated token.
"""

from __future__ import annotations

import uuid
from typing import Any

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import AnyHttpUrl
from rosalind_contracts import CONNECTOR_SCOPES
from rosalind_identity import VerifiedToken
from rosalind_identity.adapters.outbound.oidc import OIDCJWKSVerifier

from rosalind_mcp.adapters.outbound.keycloak.verifier import McpTokenVerifier
from rosalind_mcp.application.ports import (
    ConnectorGateway,
    RetrievalForbidden,
    RetrievalUnauthorized,
    RetrievalUnavailable,
    SearchInput,
)
from rosalind_mcp.config import Settings
from rosalind_mcp.domain.connector import ConnectorDenied, InsufficientScope

__all__ = ["build_mcp_server"]


def build_mcp_server(config: Settings, service: ConnectorGateway) -> MCPServer:
    token_verifier = None
    auth = None
    if config.auth_enabled:
        token_verifier = McpTokenVerifier(
            OIDCJWKSVerifier(
                issuer=config.keycloak_issuer,
                audience=config.keycloak_audience,
            )
        )
        auth = AuthSettings(
            issuer_url=AnyHttpUrl(config.keycloak_issuer),
            resource_server_url=AnyHttpUrl(config.public_url),
            required_scopes=[],
            validate_token_resource=False,
        )

    server = MCPServer(
        "rosalind",
        token_verifier=token_verifier,
        auth=auth,
    )

    @server.tool(
        name="search_emails",
        description=(
            "Search the authenticated user's email metadata and snippets. "
            "Returns bounded, citation-friendly evidence. Requires the "
            "email:search scope."
        ),
    )
    def search_emails(
        query: str | None = None,
        keywords: str | None = None,
        sender: list[str] | None = None,
        recipient: list[str] | None = None,
        participant: list[str] | None = None,
        date_from: str | None = None,
        date_before: str | None = None,
        has_attachment: bool | None = None,
        thread_of: str | None = None,
        limit: int = 10,
        cursor: str | None = None,
        mode: str = "hybrid",
    ) -> dict[str, Any]:
        filters: dict[str, object] = {}
        for key, value in (
            ("sender", sender),
            ("recipient", recipient),
            ("participant", participant),
            ("date_from", date_from),
            ("date_before", date_before),
            ("has_attachment", has_attachment),
            ("thread_of", thread_of),
        ):
            if value is not None:
                filters[key] = value
        request = SearchInput(
            filters=filters,
            query=query,
            keywords=keywords,
            limit=max(1, min(limit, 25)),
            cursor=cursor,
            view="snippet",
            mode=_mode(mode),
        )
        try:
            return service.search_emails(
                _verified_token(config), request, request_id=uuid.uuid4()
            )
        except InsufficientScope as exc:
            raise ToolError(f"insufficient_scope: {exc.scope}") from exc
        except ConnectorDenied as exc:
            raise ToolError("connector grant is not active") from exc
        except RetrievalUnauthorized as exc:
            raise ToolError("retrieval authentication failed") from exc
        except RetrievalForbidden as exc:
            raise ToolError("retrieval rejected the request") from exc
        except RetrievalUnavailable as exc:
            raise ToolError("retrieval is temporarily unavailable") from exc

    @server.tool(
        name="get_email",
        description=(
            "Fetch the bounded content and metadata of one email by its Rosalind "
            "resource reference. Requires the email:read scope."
        ),
    )
    def get_email(resource_id: str) -> dict[str, Any] | None:
        try:
            identifier = uuid.UUID(resource_id)
        except ValueError as exc:
            raise ToolError("resource_id must be a UUID") from exc
        try:
            return service.get_email(
                _verified_token(config), identifier, request_id=uuid.uuid4()
            )
        except InsufficientScope as exc:
            raise ToolError(f"insufficient_scope: {exc.scope}") from exc
        except ConnectorDenied as exc:
            raise ToolError("connector grant is not active") from exc
        except RetrievalUnauthorized as exc:
            raise ToolError("retrieval authentication failed") from exc
        except RetrievalForbidden as exc:
            raise ToolError("retrieval rejected the request") from exc
        except RetrievalUnavailable as exc:
            raise ToolError("retrieval is temporarily unavailable") from exc

    return server


def _mode(value: str) -> str:
    return value if value in ("hybrid", "lexical", "semantic") else "hybrid"


def _verified_token(config: Settings) -> VerifiedToken:
    if not config.auth_enabled:
        return VerifiedToken(
            issuer="local",
            subject="anonymous",
            client_id="local-dev",
            scopes=CONNECTOR_SCOPES,
            session_id="dev",
        )

    access = get_access_token()
    if access is None or not access.subject:
        raise ToolError("authentication required")
    claims = access.claims or {}
    session_id = claims.get("sid") or claims.get("session_state")
    return VerifiedToken(
        issuer=str(claims.get("iss") or config.keycloak_issuer),
        subject=access.subject,
        client_id=access.client_id,
        scopes=frozenset(access.scopes),
        preferred_username=_optional_str(claims.get("preferred_username")),
        email=_optional_str(claims.get("email")),
        session_id=session_id if isinstance(session_id, str) else None,
    )


def _optional_str(value: object) -> str | None:
    return value if isinstance(value, str) else None
