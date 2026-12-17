"""Composition root and ASGI app for the remote MCP connector."""

from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Any
from urllib.parse import urlparse

from mcp.server.auth.routes import create_protected_resource_routes
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import AnyHttpUrl
from rosalind_contracts import SCOPE_EMAIL_READ, SCOPE_EMAIL_SEARCH
from rosalind_identity import VerifiedToken
from rosalind_identity.adapters.outbound.control_postgres import (
    ControlAccountRepository,
)
from rosalind_identity.adapters.outbound.keycloak import (
    ClientCredentialsTokenProvider,
)
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from rosalind_mcp.adapters.inbound.mcp.server import build_mcp_server
from rosalind_mcp.adapters.outbound.auth.assertion import InternalContextSigner
from rosalind_mcp.adapters.outbound.control.grants import (
    ControlConnectorGrantStore,
)
from rosalind_mcp.adapters.outbound.retrieval.http import (
    HttpInternalRetrievalClient,
)
from rosalind_mcp.application.authorize import ConnectorAuthorizer
from rosalind_mcp.application.ports import ConnectorGateway, SearchInput
from rosalind_mcp.application.service import ConnectorService
from rosalind_mcp.config import Settings, settings
from rosalind_mcp.logging import configure_logging

__all__ = ["create_app"]


@lru_cache(maxsize=1)
def get_service() -> ConnectorService:
    current = settings
    accounts = ControlAccountRepository(
        control_database_url=current.control_database_url,
        dev_account_id=current.dev_account_id,
    )
    grants = ControlConnectorGrantStore(current.control_database_url)
    authorizer = ConnectorAuthorizer(accounts=accounts, grants=grants)
    signer = InternalContextSigner(
        issuer=current.internal_issuer,
        audience=current.internal_audience,
        private_key_path=current.internal_private_key_path,
        ttl_seconds=current.internal_ttl_seconds,
    )
    workload = ClientCredentialsTokenProvider.for_issuer(
        issuer=current.workload_issuer,
        client_id=current.workload_client_id,
        client_secret=current.workload_client_secret,
        scope=current.workload_scope,
    )
    retrieval = HttpInternalRetrievalClient(
        base_url=current.retrieval_url,
        assertion_signer=signer,
        workload_token=workload,
        timeout=current.retrieval_timeout_seconds,
    )
    return ConnectorService(authorizer=authorizer, retrieval=retrieval)


class _LazyService:
    """Build the connector service on first use instead of at import."""

    def __init__(self, factory: Any) -> None:
        self._factory = factory
        self._service: ConnectorService | None = None

    def _get(self) -> ConnectorService:
        if self._service is None:
            self._service = self._factory()
        return self._service

    def search_emails(
        self, token: VerifiedToken, request: SearchInput, *, request_id: uuid.UUID
    ) -> dict[str, object]:
        return self._get().search_emails(token, request, request_id=request_id)

    def get_email(
        self, token: VerifiedToken, resource_id: uuid.UUID, *, request_id: uuid.UUID
    ) -> dict[str, object] | None:
        return self._get().get_email(token, resource_id, request_id=request_id)


def create_app(
    config: Settings | None = None, *, service: ConnectorGateway | None = None
) -> Starlette:
    current = config or settings
    configure_logging(current.log_level, current.log_format)
    connector = service or _LazyService(get_service)
    server = build_mcp_server(current, connector)
    parsed_public_url = urlparse(current.public_url)
    public_host = parsed_public_url.netloc or current.public_url
    allowed_hosts = [public_host, "127.0.0.1:*", "localhost:*", "[::1]:*"]
    if parsed_public_url.hostname:
        allowed_hosts.append(f"{parsed_public_url.hostname}:*")
    allowed_origins = [
        "http://127.0.0.1:*",
        "http://localhost:*",
        "http://[::1]:*",
    ]
    if parsed_public_url.scheme and parsed_public_url.netloc:
        allowed_origins.append(
            f"{parsed_public_url.scheme}://{parsed_public_url.netloc}"
        )
    app = server.streamable_http_app(
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=allowed_hosts,
            allowed_origins=allowed_origins,
        )
    )

    if current.auth_enabled:
        metadata_routes = create_protected_resource_routes(
            resource_url=AnyHttpUrl(current.public_url),
            authorization_servers=[AnyHttpUrl(current.keycloak_issuer)],
            scopes_supported=[SCOPE_EMAIL_SEARCH, SCOPE_EMAIL_READ],
        )
        metadata_paths = {
            route.path for route in metadata_routes if isinstance(route, Route)
        }
        app.router.routes[:] = [
            route
            for route in app.router.routes
            if getattr(route, "path", None) not in metadata_paths
        ]
        app.router.routes.extend(metadata_routes)

    async def health(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok"})

    app.router.routes.insert(0, Route("/health", health))
    return app


app = create_app()
