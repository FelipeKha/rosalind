from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from rosalind_retrieval.adapters.inbound.http import deps
from rosalind_retrieval.adapters.inbound.http.app import app
from rosalind_retrieval.application.ports import IngestionCounts, VerifiedToken
from rosalind_retrieval.domain.search import (
    SearchMode,
    SearchRequest,
    SearchResponse,
)

client = TestClient(app)


class FakeSearchService:
    def search(self, token: VerifiedToken, request: SearchRequest) -> SearchResponse:
        return SearchResponse(
            request_id=uuid.uuid4(),
            environment_id=uuid.uuid4(),
            mode_effective=SearchMode.HYBRID,
            results=(),
            applied_filters={},
            warnings=(),
            next_cursor=None,
            total_estimate=None,
        )


def test_health_is_public() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["service"] == "retrieval"


def test_search_without_a_token_is_unauthorized() -> None:
    response = client.post("/v1/search", json={"query": "invoice"})
    assert response.status_code == 401


def test_ingestion_status_requires_a_token() -> None:
    response = client.get("/v1/ingestion/status")
    assert response.status_code == 401


def test_ingestion_status_returns_counts() -> None:
    class FakeIngestionService:
        def status(self, token: VerifiedToken) -> IngestionCounts:
            return IngestionCounts(
                emails_captured=3,
                contents_extracted=2,
                resources_indexed=1,
                chunks_indexed=5,
            )

    app.dependency_overrides[deps.authenticate_request] = lambda: None
    app.dependency_overrides[deps.get_verified_token] = lambda: VerifiedToken(
        issuer="iss", subject="sub"
    )
    app.dependency_overrides[deps.get_ingestion_status_service] = FakeIngestionService
    try:
        response = client.get("/v1/ingestion/status")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {
        "emails_captured": 3,
        "contents_extracted": 2,
        "resources_indexed": 1,
        "chunks_indexed": 5,
    }


def test_search_maps_request_and_response() -> None:
    app.dependency_overrides[deps.authenticate_request] = lambda: None
    app.dependency_overrides[deps.get_verified_token] = lambda: VerifiedToken(
        issuer="iss", subject="sub"
    )
    app.dependency_overrides[deps.get_search_service] = FakeSearchService
    try:
        response = client.post(
            "/v1/search",
            json={
                "query": "invoice",
                "mode": "hybrid",
                "filters": {"sender": ["a@example.test"]},
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["mode_effective"] == "hybrid"
    assert body["results"] == []
