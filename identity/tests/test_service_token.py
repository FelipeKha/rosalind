from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest

from rosalind_identity.adapters.outbound.keycloak import (
    ClientCredentialsTokenProvider,
    ServiceTokenError,
)


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_token_is_cached_until_expiry() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.url.path.endswith("/protocol/openid-connect/token")
        return httpx.Response(200, json={"access_token": "abc", "expires_in": 3600})

    provider = ClientCredentialsTokenProvider(
        token_url="https://keycloak.test/realms/rosalind/protocol/openid-connect/token",
        client_id="rosalind-source-worker",
        client_secret="secret",
        http_client=_client(handler),
    )

    assert provider.get_token() == "abc"
    assert provider.get_token() == "abc"
    assert calls == 1


def test_token_is_refreshed_after_expiry() -> None:
    calls = 0
    now = [0.0]

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200, json={"access_token": f"token-{calls}", "expires_in": 60}
        )

    provider = ClientCredentialsTokenProvider(
        token_url="https://keycloak.test/token",
        client_id="rosalind-indexing-worker",
        client_secret="secret",
        leeway_seconds=0,
        http_client=_client(handler),
        clock=lambda: now[0],
    )

    assert provider.get_token() == "token-1"
    now[0] = 120
    assert provider.get_token() == "token-2"


def test_token_error_is_raised() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "invalid_client"})

    provider = ClientCredentialsTokenProvider(
        token_url="https://keycloak.test/token",
        client_id="rosalind-content-worker",
        client_secret="wrong",
        http_client=_client(handler),
    )

    with pytest.raises(ServiceTokenError):
        provider.get_token()
