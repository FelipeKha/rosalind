"""FastAPI application for the Rosalind JMAP gateway.

The gateway is a protocol-aware proxy: it authenticates the caller, resolves the
account's ready mail environment from the control plane, strips untrusted
headers, forwards the request (including the bearer token so Stalwart
independently validates it), and rewrites session URLs to the public origin.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urljoin, urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from rosalind_identity import (
    AuthenticationError,
    MailEnvironmentNotFoundError,
    MailEnvironmentNotReadyError,
)
from rosalind_identity.adapters.outbound.control_postgres import (
    ControlAccountRepository,
    ControlEnvironmentRepository,
    ControlMailEnvironmentRepository,
)
from rosalind_identity.adapters.outbound.oidc import OIDCJWKSVerifier
from rosalind_identity.application.authenticator import Authenticator

from rosalind_jmap_gateway.config import Settings, settings
from rosalind_jmap_gateway.proxy import UpstreamProxy
from rosalind_jmap_gateway.rewrite import (
    rebase_url,
    response_headers,
    rewrite_session,
    strip_request_headers,
)
from rosalind_jmap_gateway.routing import (
    DefaultMailRouteResolver,
    MailRouteResolver,
    Route,
)

__all__ = ["create_app"]

logger = logging.getLogger("rosalind.jmap_gateway")

_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_UNAUTHORIZED_HEADERS = {"WWW-Authenticate": "Bearer"}


def _build_resolver(config: Settings) -> MailRouteResolver:
    verifier = OIDCJWKSVerifier(
        issuer=config.issuer,
        audience=config.audience,
        jwks_url=config.jwks_url,
    )
    authenticator = Authenticator(
        verifier=verifier,
        accounts=ControlAccountRepository(
            control_database_url=config.control_database_url
        ),
        environments=ControlEnvironmentRepository(
            control_database_url=config.control_database_url
        ),
    )
    return DefaultMailRouteResolver(
        authenticator=authenticator,
        mail_environments=ControlMailEnvironmentRepository(
            control_database_url=config.control_database_url
        ),
    )


def create_app(
    config: Settings | None = None,
    *,
    resolver: MailRouteResolver | None = None,
    upstream: UpstreamProxy | None = None,
) -> FastAPI:
    config = config or settings
    resolver = resolver or _build_resolver(config)
    proxy = upstream or UpstreamProxy(
        httpx.AsyncClient(timeout=config.request_timeout_seconds)
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await proxy.aclose()

    app = FastAPI(title="Rosalind JMAP Gateway", lifespan=lifespan)
    app.state.config = config
    app.state.resolver = resolver
    app.state.upstream = proxy

    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.origins,
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=False,
    )

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    async def session_response(request: Request, path: str) -> Response:
        config = _config(request)
        route = _route(request)
        headers = _upstream_headers(request, config)
        url = f"{route.endpoint.rstrip('/')}{path}"
        try:
            response = await _upstream(request).request(
                method="GET", url=url, headers=headers
            )
            # Stalwart redirects ``/.well-known/jmap`` to ``/jmap/session``.
            # Follow it server-side so the browser only ever sees gateway URLs.
            if response.status_code in _REDIRECTS:
                location = response.headers.get("location")
                if location:
                    response = await _upstream(request).request(
                        method="GET", url=urljoin(url, location), headers=headers
                    )
        except httpx.HTTPError as exc:
            raise _upstream_unavailable(request, exc) from exc
        if response.status_code in _REDIRECTS:
            out = response_headers(response.headers)
            location = out.get("location")
            if location is not None:
                out["location"] = rebase_url(location, config.public_url)
            return Response(status_code=response.status_code, headers=out)

        content_type = response.headers.get("content-type", "")
        if "application/json" in content_type:
            try:
                payload = response.json()
            except ValueError:
                payload = None
            if isinstance(payload, dict):
                return JSONResponse(
                    rewrite_session(payload, config.public_url),
                    status_code=response.status_code,
                    headers=response_headers(response.headers),
                )
        return Response(
            content=response.content,
            status_code=response.status_code,
            headers=response_headers(response.headers),
        )

    @app.get("/.well-known/jmap")
    async def session(request: Request) -> Response:
        return await session_response(request, "/.well-known/jmap")

    @app.get("/jmap/session")
    async def session_alias(request: Request) -> Response:
        return await session_response(request, "/jmap/session")

    @app.post("/jmap")
    @app.post("/jmap/")
    async def api(request: Request) -> Response:
        config = _config(request)
        route = _route(request)
        body = await _body(request, config)
        try:
            response = await _upstream(request).request(
                method="POST",
                url=f"{route.endpoint.rstrip('/')}/jmap/",
                headers=_upstream_headers(request, config),
                content=body,
                params=dict(request.query_params),
            )
        except httpx.HTTPError as exc:
            raise _upstream_unavailable(request, exc) from exc
        return Response(
            content=response.content,
            status_code=response.status_code,
            headers=response_headers(response.headers),
        )

    @app.post("/jmap/upload/{path:path}")
    async def upload(request: Request, path: str) -> Response:
        return await _forward_buffered(request, path)

    @app.post("/jmap/{path:path}")
    async def post_path(request: Request, path: str) -> Response:
        return await _forward_buffered(request, path)

    @app.get("/jmap/{path:path}")
    async def get_path(request: Request, path: str) -> Response:
        return await _forward_stream(request, path)

    async def _forward_buffered(request: Request, path: str) -> Response:
        config = _config(request)
        route = _route(request)
        body = await _body(request, config)
        try:
            response = await _upstream(request).request(
                method=request.method,
                url=f"{route.endpoint.rstrip('/')}/jmap/{path}",
                headers=_upstream_headers(request, config),
                content=body,
                params=dict(request.query_params),
            )
        except httpx.HTTPError as exc:
            raise _upstream_unavailable(request, exc) from exc
        return Response(
            content=response.content,
            status_code=response.status_code,
            headers=response_headers(response.headers),
        )

    async def _forward_stream(request: Request, path: str) -> Response:
        config = _config(request)
        route = _route(request)
        try:
            response = await _upstream(request).stream(
                method="GET",
                url=f"{route.endpoint.rstrip('/')}/jmap/{path}",
                headers=_upstream_headers(request, config),
                params=dict(request.query_params),
            )
        except httpx.HTTPError as exc:
            raise _upstream_unavailable(request, exc) from exc

        async def body() -> AsyncIterator[bytes]:
            try:
                async for chunk in response.aiter_bytes():
                    yield chunk
            finally:
                await response.aclose()

        return StreamingResponse(
            body(),
            status_code=response.status_code,
            headers=response_headers(response.headers),
        )

    return app


def _upstream_unavailable(request: Request, exc: httpx.HTTPError) -> HTTPException:
    logger.warning(
        "upstream_unavailable",
        extra={
            "path": request.url.path,
            "error": type(exc).__name__,
        },
    )
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Mail environment is temporarily unreachable",
        headers={"Retry-After": "5"},
    )


def _config(request: Request) -> Settings:
    return request.app.state.config


def _upstream(request: Request) -> UpstreamProxy:
    return request.app.state.upstream


def _bearer(request: Request) -> str | None:
    scheme, _, credentials = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        return None
    return credentials.strip() or None


def _route(request: Request) -> Route:
    resolver: MailRouteResolver = request.app.state.resolver
    try:
        route = resolver.resolve(_bearer(request))
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers=_UNAUTHORIZED_HEADERS,
        ) from exc
    except (MailEnvironmentNotFoundError, MailEnvironmentNotReadyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Mail environment is being provisioned",
            headers={"Retry-After": "5"},
        ) from exc
    logger.info(
        "route_resolved",
        extra={
            "account_id": str(route.account_id),
            "environment_id": str(route.environment_id),
            "path": request.url.path,
        },
    )
    return route


def _upstream_headers(request: Request, config: Settings) -> dict[str, str]:
    headers = strip_request_headers(request.headers)
    if request.client is not None and request.client.host:
        headers["x-forwarded-for"] = request.client.host
    base = urlsplit(config.public_url)
    headers["x-forwarded-proto"] = base.scheme
    headers["x-forwarded-host"] = base.netloc
    return headers


async def _body(request: Request, config: Settings) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            too_large = int(declared) > config.max_body_bytes
        except ValueError:
            too_large = False
        if too_large:
            raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
    body = await request.body()
    if len(body) > config.max_body_bytes:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
    return body
