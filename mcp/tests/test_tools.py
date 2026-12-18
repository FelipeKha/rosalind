from __future__ import annotations

import asyncio
import uuid

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from rosalind_mcp.adapters.inbound.mcp.server import build_mcp_server
from rosalind_mcp.application.ports import (
    RetrievalForbidden,
    RetrievalUnauthorized,
    SearchInput,
)
from rosalind_mcp.config import Settings


class FakeGateway:
    def __init__(self, error: Exception | None = None) -> None:
        self.searches: list[SearchInput] = []
        self.gets: list[uuid.UUID] = []
        self._error = error

    def search_emails(
        self, token: object, request: SearchInput, *, request_id: uuid.UUID
    ) -> dict[str, object]:
        if self._error is not None:
            raise self._error
        self.searches.append(request)
        return {"results": [{"resource_id": "r1"}]}

    def get_email(
        self, token: object, resource_id: uuid.UUID, *, request_id: uuid.UUID
    ) -> dict[str, object] | None:
        if self._error is not None:
            raise self._error
        self.gets.append(resource_id)
        return {"resource_id": str(resource_id)}


def _config() -> Settings:
    return Settings(
        auth_enabled=False,
        dev_account_id=uuid.uuid4(),
        internal_private_key_path="",
    )


def test_search_tool_calls_gateway() -> None:
    gateway = FakeGateway()
    server = build_mcp_server(_config(), gateway)

    result = asyncio.run(server.call_tool("search_emails", {"query": "invoice"}))

    assert result is not None
    assert len(gateway.searches) == 1
    assert gateway.searches[0].query == "invoice"
    assert gateway.searches[0].limit == 10


def test_search_tool_clamps_limit_and_drops_tenant_fields() -> None:
    gateway = FakeGateway()
    server = build_mcp_server(_config(), gateway)

    asyncio.run(
        server.call_tool(
            "search_emails",
            {
                "query": "invoice",
                "limit": 999,
                "sender": ["a@example.test"],
                "source_accounts": ["forbidden"],
            },
        )
    )

    request = gateway.searches[0]
    assert request.limit == 25
    assert request.filters == {"sender": ["a@example.test"]}


def test_get_tool_rejects_non_uuid() -> None:
    gateway = FakeGateway()
    server = build_mcp_server(_config(), gateway)

    with pytest.raises(ToolError):
        asyncio.run(server.call_tool("get_email", {"resource_id": "not-a-uuid"}))


def test_get_tool_calls_gateway() -> None:
    gateway = FakeGateway()
    server = build_mcp_server(_config(), gateway)
    resource_id = uuid.uuid4()

    result = asyncio.run(
        server.call_tool("get_email", {"resource_id": str(resource_id)})
    )

    assert result is not None
    assert gateway.gets == [resource_id]


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (
            RetrievalUnauthorized("bad workload token"),
            "retrieval authentication failed",
        ),
        (RetrievalForbidden("denied"), "retrieval rejected the request"),
    ],
)
def test_retrieval_errors_are_distinguished(error: Exception, message: str) -> None:
    server = build_mcp_server(_config(), FakeGateway(error))

    with pytest.raises(ToolError, match=message):
        asyncio.run(server.call_tool("search_emails", {"query": "invoice"}))

    with pytest.raises(ToolError, match=message):
        asyncio.run(server.call_tool("get_email", {"resource_id": str(uuid.uuid4())}))
