from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from rosalind_rag.adapters.inbound.http import deps
from rosalind_rag.adapters.inbound.http.app import app
from rosalind_rag.application.ports import LLMStatus
from rosalind_rag.domain.answer import AnswerRequest, AnswerResponse

client = TestClient(app)


class FakeAnswerService:
    def answer(self, token: str, request: AnswerRequest) -> AnswerResponse:
        return AnswerResponse(
            request_id=str(uuid.uuid4()),
            retrieval_request_id=str(uuid.uuid4()),
            answer="The invoice number is 123.",
            citations=(),
            insufficient_evidence=False,
            warnings=(),
            model="fake-model",
        )


def test_health_is_public() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["service"] == "rag"


def test_answer_without_a_token_is_unauthorized() -> None:
    response = client.post("/v1/answer", json={"query": "invoice?"})
    assert response.status_code == 401


def test_llm_status_without_a_token_is_unauthorized() -> None:
    response = client.get("/v1/llm/status")
    assert response.status_code == 401


def test_llm_status_returns_safe_fields() -> None:
    class FakeStatusProvider:
        def status(self) -> LLMStatus:
            return LLMStatus(
                connected=True,
                model="llama3.1",
                model_available=True,
            )

    app.dependency_overrides[deps.authenticate_request] = lambda: None
    app.dependency_overrides[deps.get_llm_status_provider] = FakeStatusProvider
    try:
        response = client.get("/v1/llm/status")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {
        "connected": True,
        "model": "llama3.1",
        "model_available": True,
        "error_code": None,
    }


def test_answer_requires_scope_when_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeVerifier:
        def verify(self, token: str) -> deps.VerifiedToken:
            return deps.VerifiedToken(issuer="iss", subject="sub")

    app.dependency_overrides[deps.get_verifier] = FakeVerifier
    monkeypatch.setattr(deps.settings, "enforce_scopes", True)
    try:
        response = client.post(
            "/v1/answer",
            json={"query": "invoice?"},
            headers={"Authorization": "Bearer token"},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401


def test_answer_maps_request_and_response() -> None:
    app.dependency_overrides[deps.authenticate_request] = lambda: None
    app.dependency_overrides[deps.get_bearer_token] = lambda: "token"
    app.dependency_overrides[deps.get_answer_service] = FakeAnswerService
    try:
        response = client.post(
            "/v1/answer",
            json={"query": "What is the invoice number?"},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "The invoice number is 123."
    assert body["insufficient_evidence"] is False
