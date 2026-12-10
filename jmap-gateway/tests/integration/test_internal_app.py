from __future__ import annotations

import base64
import uuid

import httpx
from fastapi.testclient import TestClient
from rosalind_identity import MailEnvironmentNotReadyError

from rosalind_jmap_gateway.config import Settings
from rosalind_jmap_gateway.internal import create_internal_app
from rosalind_jmap_gateway.proxy import UpstreamProxy
from rosalind_jmap_gateway.routing import Route
from rosalind_jmap_gateway.source_routing import SourceAuthError


def _settings() -> Settings:
    return Settings(internal_public_url="https://internal.example")


def _basic(username: str, password: str) -> dict[str, str]:
    encoded = base64.b64encode(f"{username}:{password}".encode()).decode()
    return {"Authorization": f"Basic {encoded}"}


class FakeResolver:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[str, str]] = []

    def resolve(self, username: str, password: str) -> Route:
        self.calls.append((username, password))
        if self.error is not None:
            raise self.error
        if not password.startswith("app_"):
            raise SourceAuthError("not an app password")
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
        return httpx.Response(404)

    upstream = UpstreamProxy(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return TestClient(
        create_internal_app(_settings(), resolver=resolver, upstream=upstream)
    )


def test_basic_app_password_is_forwarded_and_urls_rewritten() -> None:
    resolver = FakeResolver()
    calls: list[httpx.Request] = []
    with _app(resolver=resolver, calls=calls) as client:
        response = client.get(
            "/.well-known/jmap",
            headers=_basic("alice@rosalind.test", "app_secret"),
        )

    assert response.status_code == 200
    assert resolver.calls == [("alice@rosalind.test", "app_secret")]
    assert response.json()["apiUrl"] == "https://internal.example/jmap/"
    assert "private" not in response.text
    assert calls[0].headers["authorization"].startswith("Basic ")


def test_missing_credentials_are_unauthorized() -> None:
    with _app(resolver=FakeResolver(), calls=[]) as client:
        response = client.get("/.well-known/jmap")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Basic"


def test_bearer_token_is_rejected() -> None:
    with _app(resolver=FakeResolver(), calls=[]) as client:
        response = client.get(
            "/.well-known/jmap", headers={"Authorization": "Bearer user-token"}
        )

    assert response.status_code == 401


def test_non_app_password_is_rejected() -> None:
    with _app(resolver=FakeResolver(), calls=[]) as client:
        response = client.get(
            "/.well-known/jmap",
            headers=_basic("alice@rosalind.test", "user-password"),
        )

    assert response.status_code == 401


def test_not_ready_environment_fails_closed() -> None:
    resolver = FakeResolver(error=MailEnvironmentNotReadyError("suspended"))
    with _app(resolver=resolver, calls=[]) as client:
        response = client.get(
            "/.well-known/jmap",
            headers=_basic("alice@rosalind.test", "app_secret"),
        )

    assert response.status_code == 503
    assert response.headers["retry-after"] == "5"


def test_api_post_is_forwarded_with_basic_auth() -> None:
    calls: list[httpx.Request] = []
    body = b'{"methodCalls": [], "using": []}'
    with _app(resolver=FakeResolver(), calls=calls) as client:
        response = client.post(
            "/jmap/",
            content=body,
            headers={
                **_basic("alice@rosalind.test", "app_secret"),
                "Content-Type": "application/json",
            },
        )

    assert response.status_code == 200
    assert calls[0].url.path == "/jmap/"
    assert calls[0].content == body
    assert calls[0].headers["authorization"].startswith("Basic ")
