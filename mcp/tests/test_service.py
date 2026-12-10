from __future__ import annotations

import uuid

import pytest
from rosalind_contracts import SCOPE_EMAIL_READ, SCOPE_EMAIL_SEARCH
from rosalind_identity import VerifiedToken

from rosalind_mcp.application.ports import SearchInput
from rosalind_mcp.application.service import ConnectorService
from rosalind_mcp.domain.connector import (
    ConnectorContext,
    InsufficientScope,
)

ACCOUNT_ID = uuid.uuid4()
CONNECTION_ID = uuid.uuid4()


class FakeAuthorizer:
    def __init__(self, scopes: frozenset[str]) -> None:
        self._scopes = scopes

    def authorize(self, token: VerifiedToken) -> ConnectorContext:
        return ConnectorContext(
            account_id=ACCOUNT_ID,
            keycloak_subject=token.subject,
            connection_id=CONNECTION_ID,
            oauth_client_id="rosalind-mcp",
            scopes=self._scopes,
        )


class FakeRetrieval:
    def __init__(self) -> None:
        self.searches: list[SearchInput] = []
        self.gets: list[uuid.UUID] = []

    def search(
        self, context: ConnectorContext, request: SearchInput, *, request_id: uuid.UUID
    ) -> dict[str, object]:
        self.searches.append(request)
        return {
            "environment_id": "internal",
            "results": [{"resource_id": "x", "source_account_id": "internal"}],
        }

    def get_email(
        self,
        context: ConnectorContext,
        resource_id: uuid.UUID,
        *,
        request_id: uuid.UUID,
    ) -> dict[str, object] | None:
        self.gets.append(resource_id)
        return {
            "resource_id": str(resource_id),
            "source_account_id": "internal",
        }


def _token() -> VerifiedToken:
    return VerifiedToken(
        issuer="issuer",
        subject="subject-1",
        client_id="rosalind-mcp",
        scopes=frozenset({SCOPE_EMAIL_SEARCH, SCOPE_EMAIL_READ}),
        session_id="session-1",
    )


def _service(scopes: frozenset[str]) -> tuple[ConnectorService, FakeRetrieval]:
    retrieval = FakeRetrieval()
    return (
        ConnectorService(
            authorizer=FakeAuthorizer(scopes),  # type: ignore[arg-type]
            retrieval=retrieval,
        ),
        retrieval,
    )


def test_search_requires_search_scope() -> None:
    service, _ = _service(frozenset({SCOPE_EMAIL_SEARCH}))
    result = service.search_emails(
        _token(), SearchInput(query="invoice"), request_id=uuid.uuid4()
    )
    assert result["results"]
    assert "environment_id" not in result
    first = result["results"][0]  # type: ignore[index]
    assert isinstance(first, dict)
    assert "source_account_id" not in first


def test_search_without_scope_is_denied() -> None:
    service, retrieval = _service(frozenset({SCOPE_EMAIL_READ}))
    with pytest.raises(InsufficientScope):
        service.search_emails(
            _token(), SearchInput(query="invoice"), request_id=uuid.uuid4()
        )
    assert retrieval.searches == []


def test_get_requires_read_scope() -> None:
    service, retrieval = _service(frozenset({SCOPE_EMAIL_READ}))
    resource_id = uuid.uuid4()
    result = service.get_email(_token(), resource_id, request_id=uuid.uuid4())
    assert result is not None
    assert "source_account_id" not in result
    assert retrieval.gets == [resource_id]


def test_get_without_scope_is_denied() -> None:
    service, retrieval = _service(frozenset({SCOPE_EMAIL_SEARCH}))
    with pytest.raises(InsufficientScope):
        service.get_email(_token(), uuid.uuid4(), request_id=uuid.uuid4())
    assert retrieval.gets == []
