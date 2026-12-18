from __future__ import annotations

import json
import uuid
from collections.abc import Callable

import httpx
import pytest
from rosalind_contracts import INTERNAL_CONTEXT_HEADER, SCOPE_EMAIL_SEARCH

from rosalind_mcp.adapters.outbound.retrieval.http import (
    HttpInternalRetrievalClient,
)
from rosalind_mcp.application.ports import (
    RetrievalForbidden,
    RetrievalUnauthorized,
    RetrievalUnavailable,
    SearchInput,
)
from rosalind_mcp.domain.connector import ConnectorContext

ACCOUNT_ID = uuid.uuid4()
CONNECTION_ID = uuid.uuid4()


class FakeSigner:
    def sign(self, context: ConnectorContext, *, request_id: uuid.UUID) -> str:
        return f"assertion-{request_id}"


class FakeWorkload:
    def get_token(self) -> str:
        return "workload-token"


def _context() -> ConnectorContext:
    return ConnectorContext(
        account_id=ACCOUNT_ID,
        keycloak_subject="subject-1",
        connection_id=CONNECTION_ID,
        oauth_client_id="rosalind-mcp",
        scopes=frozenset({SCOPE_EMAIL_SEARCH}),
    )


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
) -> HttpInternalRetrievalClient:
    return HttpInternalRetrievalClient(
        base_url="http://retrieval.test",
        assertion_signer=FakeSigner(),
        workload_token=FakeWorkload(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_search_sends_internal_headers_and_whitelists_filters() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["auth"] = request.headers["Authorization"]
        captured["context"] = request.headers[INTERNAL_CONTEXT_HEADER]
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"results": []})

    request_id = uuid.uuid4()
    client = _client(handler)
    result = client.search(
        _context(),
        SearchInput(
            query="invoice",
            filters={
                "sender": ["a@example.test"],
                "source_accounts": ["forbidden"],
                "account_id": "forbidden",
            },
        ),
        request_id=request_id,
    )

    assert result == {"results": []}
    assert captured["path"] == "/internal/v1/emails/search"
    assert captured["auth"] == "Bearer workload-token"
    assert captured["context"] == f"assertion-{request_id}"
    body = captured["body"]
    assert isinstance(body, dict)
    assert body["filters"] == {"sender": ["a@example.test"]}


def test_unauthorized_is_raised() -> None:
    client = _client(lambda request: httpx.Response(401))
    with pytest.raises(RetrievalUnauthorized):
        client.search(_context(), SearchInput(query="x"), request_id=uuid.uuid4())


def test_forbidden_is_raised() -> None:
    client = _client(lambda request: httpx.Response(403))
    with pytest.raises(RetrievalForbidden):
        client.search(_context(), SearchInput(query="x"), request_id=uuid.uuid4())


def test_server_error_is_unavailable() -> None:
    client = _client(lambda request: httpx.Response(500))
    with pytest.raises(RetrievalUnavailable):
        client.search(_context(), SearchInput(query="x"), request_id=uuid.uuid4())


def test_get_email_returns_none_on_404() -> None:
    client = _client(lambda request: httpx.Response(404))
    assert client.get_email(_context(), uuid.uuid4(), request_id=uuid.uuid4()) is None
