from __future__ import annotations

from collections.abc import Callable

import httpx

from rosalind_rag.adapters.outbound.llm.ollama import OllamaChatLLM


def _llm(handler: Callable[[httpx.Request], httpx.Response]) -> OllamaChatLLM:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return OllamaChatLLM(
        base_url="http://llm.test/v1",
        model="llama3.1",
        client=client,
    )


def test_status_reports_connected_and_model_available() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/models"
        return httpx.Response(
            200,
            json={"data": [{"id": "llama3.1:latest"}]},
        )

    status = _llm(handler).status()
    assert status.connected is True
    assert status.model_available is True
    assert status.error_code is None


def test_status_reports_model_missing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"id": "other-model"}]})

    status = _llm(handler).status()
    assert status.connected is True
    assert status.model_available is False
    assert status.error_code == "model_missing"


def test_status_reports_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    status = _llm(handler).status()
    assert status.connected is False
    assert status.error_code == "unreachable"
