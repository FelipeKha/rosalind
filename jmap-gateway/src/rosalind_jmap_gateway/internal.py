"""Internal mTLS JMAP listener for server-side source integration.

The public listener authenticates user bearer tokens. This listener is separate
and internal-only: it requires a workload client certificate (enforced by the
TLS terminator) and accepts HTTP Basic app passwords only. The route is resolved
from the mailbox address; Stalwart validates the app password and enforces its
read-only permissions. User bearer tokens are rejected.
"""

from __future__ import annotations

import base64
import binascii
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, StreamingResponse
from rosalind_identity import MailEnvironmentNotFoundError, MailEnvironmentNotReadyError
from rosalind_identity.adapters.outbound.control_postgres import (
    ControlAccountRepository,
    ControlMailEnvironmentRepository,
)

from rosalind_jmap_gateway.config import Settings, settings
from rosalind_jmap_gateway.proxy import UpstreamProxy
from rosalind_jmap_gateway.rewrite import (
    response_headers,
    rewrite_session,
    strip_request_headers,
)
from rosalind_jmap_gateway.routing import Route
from rosalind_jmap_gateway.source_routing import (
    ControlSourceRouteResolver,
    SourceAuthError,
    SourceRouteResolver,
)

__all__ = ["create_internal_app"]

_REDIRECTS = frozenset({301, 302, 303, 307, 308})


def _build_resolver(config: Settings) -> SourceRouteResolver:
    return ControlSourceRouteResolver(
        accounts=ControlAccountRepository(
            control_database_url=config.control_database_url
        ),
        mail_environments=ControlMailEnvironmentRepository(
            control_database_url=config.control_database_url
        ),
    )


def create_internal_app(
    config: Settings | None = None,
    *,
    resolver: SourceRouteResolver | None = None,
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

    app = FastAPI(title="Rosalind Internal JMAP Gateway", lifespan=lifespan)
    app.state.config = config
    app.state.resolver = resolver
    app.state.upstream = proxy

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/.well-known/jmap")
    async def session(request: Request) -> Response:
        return await _session(request, "/.well-known/jmap")

    @app.get("/jmap/session")
    async def session_alias(request: Request) -> Response:
        return await _session(request, "/jmap/session")

    async def _session(request: Request, path: str) -> Response:
        route = _route(request)
        headers = _upstream_headers(request)
        url = f"{route.endpoint.rstrip('/')}{path}"
        try:
            response = await proxy.request(method="GET", url=url, headers=headers)
            if response.status_code in _REDIRECTS:
                location = response.headers.get("location")
                if location:
                    response = await proxy.request(
                        method="GET",
                        url=_join(url, location),
                        headers=headers,
                    )
        except httpx.HTTPError as exc:
            raise _upstream_unavailable(exc) from exc

        content_type = response.headers.get("content-type", "")
        if "application/json" in content_type:
            payload = response.json()
            if isinstance(payload, dict):
                return JSONResponse(
                    rewrite_session(payload, config.internal_public_url),
                    status_code=response.status_code,
                    headers=response_headers(response.headers),
                )
        return Response(
            content=response.content,
            status_code=response.status_code,
            headers=response_headers(response.headers),
        )

    @app.post("/jmap")
    @app.post("/jmap/")
    async def api(request: Request) -> Response:
        route = _route(request)
        body = await request.body()
        try:
            response = await proxy.request(
                method="POST",
                url=f"{route.endpoint.rstrip('/')}/jmap/",
                headers=_upstream_headers(request),
                content=body,
                params=dict(request.query_params),
            )
        except httpx.HTTPError as exc:
            raise _upstream_unavailable(exc) from exc
        return Response(
            content=response.content,
            status_code=response.status_code,
            headers=response_headers(response.headers),
        )

    @app.api_route("/jmap/{path:path}", methods=["GET", "POST"])
    async def forward(request: Request, path: str) -> Response:
        route = _route(request)
        headers = _upstream_headers(request)
        url = f"{route.endpoint.rstrip('/')}/jmap/{path}"
        if request.method == "GET":
            try:
                response = await proxy.stream(
                    method="GET",
                    url=url,
                    headers=headers,
                    params=dict(request.query_params),
                )
            except httpx.HTTPError as exc:
                raise _upstream_unavailable(exc) from exc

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

        payload = await request.body()
        try:
            response = await proxy.request(
                method="POST",
                url=url,
                headers=headers,
                content=payload,
                params=dict(request.query_params),
            )
        except httpx.HTTPError as exc:
            raise _upstream_unavailable(exc) from exc
        return Response(
            content=response.content,
            status_code=response.status_code,
            headers=response_headers(response.headers),
        )

    def _route(request: Request) -> Route:
        credentials = _basic_credentials(request)
        if credentials is None:
            raise _unauthorized()
        username, password = credentials
        try:
            return resolver.resolve(username, password)
        except SourceAuthError as exc:
            raise _unauthorized() from exc
        except (MailEnvironmentNotFoundError, MailEnvironmentNotReadyError) as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Mail environment is being provisioned",
                headers={"Retry-After": "5"},
            ) from exc

    return app


def _basic_credentials(request: Request) -> tuple[str, str] | None:
    scheme, _, encoded = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "basic" or not encoded:
        return None
    try:
        decoded = base64.b64decode(encoded, validate=True).decode("utf-8")
    except binascii.Error, UnicodeDecodeError:
        return None
    username, sep, password = decoded.partition(":")
    if not sep or not username:
        return None
    return username, password


def _upstream_headers(request: Request) -> dict[str, str]:
    # Keep Authorization (Basic) so Stalwart validates the app password; strip
    # tenant/forwarding/hop-by-hop headers.
    return strip_request_headers(request.headers)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Connector authentication failed",
        headers={"WWW-Authenticate": "Basic"},
    )


def _upstream_unavailable(exc: httpx.HTTPError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Mail environment is temporarily unreachable",
        headers={"Retry-After": "5"},
    )


def _join(base: str, location: str) -> str:
    from urllib.parse import urljoin

    return urljoin(base, location)


def main() -> None:
    """Run the internal listener. Client-cert verification happens in uvicorn."""
    import ssl

    import uvicorn

    config = settings
    client_cert_requirement = (
        int(
            ssl.CERT_REQUIRED
            if config.internal_require_client_cert
            else ssl.CERT_OPTIONAL
        )
        if config.internal_tls_ca
        else int(ssl.CERT_NONE)
    )
    uvicorn.run(
        create_internal_app(config),
        host=config.internal_host,
        port=config.internal_port,
        ssl_certfile=config.internal_tls_cert,
        ssl_keyfile=config.internal_tls_key,
        ssl_ca_certs=config.internal_tls_ca,
        ssl_cert_reqs=client_cert_requirement,
    )


if __name__ == "__main__":
    main()
