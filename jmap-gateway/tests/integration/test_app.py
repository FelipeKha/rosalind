from __future__ import annotations

import uuid

import httpx
from fastapi.testclient import TestClient
from rosalind_identity import InvalidTokenError, MailEnvironmentNotReadyError

from rosalind_jmap_gateway.adapters.inbound.http.app import create_app
from rosalind_jmap_gateway.config import Settings
from rosalind_jmap_gateway.proxy import UpstreamProxy
from rosalind_jmap_gateway.routing import Route


def _settings() -> Settings:
    return Settings(
        issuer="https://issuer.example",
        audience="stalwart-mail",
        public_url="https://gateway.example",
    )


class FakeResolver:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.error = error
        self.tokens: list[str | None] = []

    def resolve(self, token: str | None) -> Route:
        self.tokens.append(token)
        if self.error is not None:
            raise self.error
        if token != "good":
            raise InvalidTokenError("bad token")
        return Route(
            account_id=uuid.uuid4(),
            environment_id=uuid.uuid4(),
            endpoint="http://private:8080",
        )


def _app(*, resolver: FakeResolver, calls: list[httpx.Request]) -> TestClient:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/.well-known/jmap":
            return httpx.Response(
                200,
                json={
                    "capabilities": {},
                    "apiUrl": "http://private:8080/jmap/",
                    "downloadUrl": "http://private:8080/jmap/download/{a}/{b}/{c}",
                    "uploadUrl": "http://private:8080/jmap/upload/{a}/",
                    "eventSourceUrl": "http://private:8080/jmap/event/",
                },
                headers={"content-type": "application/json"},
            )
        if request.url.path == "/jmap/":
            return httpx.Response(
                200,
                json={"methodResponses": []},
                headers={"content-type": "application/json"},
            )
        if request.url.path.startswith("/jmap/download/"):
            return httpx.Response(
                200,
                content=b"blob",
                headers={"content-type": "application/octet-stream"},
            )
        return httpx.Response(404)

    upstream = UpstreamProxy(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return TestClient(create_app(_settings(), resolver=resolver, upstream=upstream))


def test_session_discovery_rewrites_urls_and_strips_headers() -> None:
    resolver = FakeResolver()
    calls: list[httpx.Request] = []
    with _app(resolver=resolver, calls=calls) as client:
        response = client.get(
            "/.well-known/jmap",
            headers={
                "Authorization": "Bearer good",
                "X-Tenant": "other-user",
                "X-Forwarded-For": "1.2.3.4",
                "X-Environment": "other-env",
                "Cookie": "secret=1",
            },
        )

    assert response.status_code == 200
    assert resolver.tokens == ["good"]
    payload = response.json()
    assert payload["apiUrl"] == "https://gateway.example/jmap/"
    assert payload["downloadUrl"].startswith("https://gateway.example/")
    assert "private" not in response.text

    upstream_request = calls[0]
    assert upstream_request.url.host == "private"
    assert upstream_request.headers["authorization"] == "Bearer good"
    assert "x-tenant" not in upstream_request.headers
    assert "x-environment" not in upstream_request.headers
    assert "cookie" not in upstream_request.headers
    assert upstream_request.headers["x-forwarded-for"] != "1.2.3.4"
    assert upstream_request.headers["x-forwarded-proto"] == "https"


def test_session_redirect_is_followed_and_rewritten() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/.well-known/jmap":
            return httpx.Response(307, headers={"location": "/jmap/session"})
        if request.url.path == "/jmap/session":
            return httpx.Response(
                200,
                json={
                    "capabilities": {},
                    "apiUrl": "https://rosalind.test/jmap/",
                },
                headers={"content-type": "application/json"},
            )
        return httpx.Response(404)

    upstream = UpstreamProxy(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    app = create_app(_settings(), resolver=FakeResolver(), upstream=upstream)
    with TestClient(app) as client:
        response = client.get(
            "/.well-known/jmap", headers={"Authorization": "Bearer good"}
        )

    assert response.status_code == 200
    assert response.json()["apiUrl"] == "https://gateway.example/jmap/"


def test_missing_token_is_unauthorized() -> None:
    resolver = FakeResolver()
    with _app(resolver=resolver, calls=[]) as client:
        response = client.get("/.well-known/jmap")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_unauthorized_identity_is_unauthorized() -> None:
    resolver = FakeResolver(error=InvalidTokenError("bad"))
    with _app(resolver=resolver, calls=[]) as client:
        response = client.get(
            "/.well-known/jmap", headers={"Authorization": "Bearer bad"}
        )

    assert response.status_code == 401


def test_non_ready_environment_fails_closed() -> None:
    resolver = FakeResolver(error=MailEnvironmentNotReadyError("suspended"))
    with _app(resolver=resolver, calls=[]) as client:
        response = client.get(
            "/.well-known/jmap", headers={"Authorization": "Bearer good"}
        )

    assert response.status_code == 503
    assert response.headers["retry-after"] == "5"


def test_upstream_connect_error_returns_cors_503() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    upstream = UpstreamProxy(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    app = create_app(_settings(), resolver=FakeResolver(), upstream=upstream)
    with TestClient(app) as client:
        response = client.get(
            "/.well-known/jmap",
            headers={
                "Authorization": "Bearer good",
                "Origin": "https://mail.rosalind.test",
            },
        )

    assert response.status_code == 503
    assert response.headers["retry-after"] == "5"
    assert (
        response.headers["access-control-allow-origin"] == "https://mail.rosalind.test"
    )
    assert response.json()["detail"] == ("Mail environment is temporarily unreachable")


def test_api_post_is_forwarded() -> None:
    resolver = FakeResolver()
    calls: list[httpx.Request] = []
    body = b'{"methodCalls": [], "using": []}'
    with _app(resolver=resolver, calls=calls) as client:
        response = client.post(
            "/jmap/",
            content=body,
            headers={
                "Authorization": "Bearer good",
                "Content-Type": "application/json",
            },
        )

    assert response.status_code == 200
    assert response.json() == {"methodResponses": []}
    assert calls[0].url.path == "/jmap/"
    assert calls[0].content == body


def test_download_is_streamed_from_private_endpoint() -> None:
    resolver = FakeResolver()
    calls: list[httpx.Request] = []
    with _app(resolver=resolver, calls=calls) as client:
        response = client.get(
            "/jmap/download/account/blob/file.txt",
            headers={"Authorization": "Bearer good"},
        )

    assert response.status_code == 200
    assert response.content == b"blob"
    assert calls[0].url.host == "private"
    assert calls[0].url.path == "/jmap/download/account/blob/file.txt"


def test_cross_tenant_headers_do_not_influence_routing() -> None:
    resolver = FakeResolver()
    calls: list[httpx.Request] = []
    with _app(resolver=resolver, calls=calls) as client:
        client.get(
            "/.well-known/jmap",
            headers={
                "Authorization": "Bearer good",
                "Host": "evil.example",
                "X-Tenant": "victim",
                "X-Rosalind-Environment": "victim-env",
            },
        )

    assert resolver.tokens == ["good"]
    assert calls[0].url.host == "private"
    assert "x-tenant" not in calls[0].headers


class MappingResolver:
    def __init__(self) -> None:
        self.routes = {
            "token-a": Route(
                account_id=uuid.uuid4(),
                environment_id=uuid.uuid4(),
                endpoint="http://private-a:8080",
            ),
            "token-b": Route(
                account_id=uuid.uuid4(),
                environment_id=uuid.uuid4(),
                endpoint="http://private-b:8080",
            ),
        }

    def resolve(self, token: str | None) -> Route:
        try:
            return self.routes[token or ""]
        except KeyError as exc:
            raise InvalidTokenError("unknown token") from exc


def test_tokens_route_to_isolated_environments() -> None:
    seen: list[tuple[str | None, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.headers.get("authorization"), request.url.host))
        return httpx.Response(
            200,
            json={
                "capabilities": {},
                "apiUrl": f"http://{request.url.host}:8080/jmap/",
            },
            headers={"content-type": "application/json"},
        )

    upstream = UpstreamProxy(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    app = create_app(_settings(), resolver=MappingResolver(), upstream=upstream)
    with TestClient(app) as client:
        first = client.get(
            "/.well-known/jmap", headers={"Authorization": "Bearer token-a"}
        )
        second = client.get(
            "/.well-known/jmap", headers={"Authorization": "Bearer token-b"}
        )

    assert first.json()["apiUrl"] == "https://gateway.example/jmap/"
    assert second.json()["apiUrl"] == "https://gateway.example/jmap/"
    assert seen == [
        ("Bearer token-a", "private-a"),
        ("Bearer token-b", "private-b"),
    ]
