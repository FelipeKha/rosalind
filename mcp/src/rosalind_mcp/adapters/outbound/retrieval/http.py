"""HTTP client for the internal retrieval API.

Each call carries a workload bearer token and the signed internal context. The
external MCP token is never forwarded.
"""

from __future__ import annotations

import uuid

import httpx
from rosalind_contracts import INTERNAL_CONTEXT_HEADER

from rosalind_mcp.application.ports import (
    AssertionSigner,
    RetrievalForbidden,
    RetrievalUnauthorized,
    RetrievalUnavailable,
    SearchInput,
    WorkloadTokenProvider,
)
from rosalind_mcp.domain.connector import ConnectorContext

__all__ = ["HttpInternalRetrievalClient"]

_ALLOWED_FILTERS = frozenset(
    {
        "sender",
        "recipient",
        "participant",
        "date_from",
        "date_before",
        "has_attachment",
        "thread_of",
        "include_trash_spam",
    }
)


class HttpInternalRetrievalClient:
    def __init__(
        self,
        *,
        base_url: str,
        assertion_signer: AssertionSigner,
        workload_token: WorkloadTokenProvider,
        timeout: float = 60.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not base_url:
            raise ValueError("retrieval url must not be empty")
        self._base_url = base_url.rstrip("/")
        self._signer = assertion_signer
        self._workload = workload_token
        self._client = client or httpx.Client(timeout=timeout)

    def search(
        self,
        context: ConnectorContext,
        request: SearchInput,
        *,
        request_id: uuid.UUID,
    ) -> dict[str, object]:
        payload: dict[str, object] = {
            "query": request.query,
            "keywords": request.keywords,
            "filters": _clean_filters(request.filters),
            "limit": request.limit,
            "cursor": request.cursor,
            "view": request.view,
            "mode": request.mode,
        }
        response = self._request(
            "POST",
            "/internal/v1/emails/search",
            context,
            request_id,
            json=payload,
        )
        return _json_object(response)

    def get_email(
        self,
        context: ConnectorContext,
        resource_id: uuid.UUID,
        *,
        request_id: uuid.UUID,
    ) -> dict[str, object] | None:
        response = self._request(
            "GET",
            f"/internal/v1/emails/{resource_id}",
            context,
            request_id,
        )
        if response.status_code == 404:
            return None
        return _json_object(response)

    def _request(
        self,
        method: str,
        path: str,
        context: ConnectorContext,
        request_id: uuid.UUID,
        *,
        json: dict[str, object] | None = None,
    ) -> httpx.Response:
        headers = {
            "Authorization": f"Bearer {self._workload.get_token()}",
            INTERNAL_CONTEXT_HEADER: self._signer.sign(context, request_id=request_id),
        }
        try:
            response = self._client.request(
                method,
                f"{self._base_url}{path}",
                headers=headers,
                json=json,
            )
        except httpx.HTTPError as exc:
            raise RetrievalUnavailable("retrieval service is unreachable") from exc

        if response.status_code == 401:
            raise RetrievalUnauthorized(
                "retrieval could not authenticate the workload request"
            )
        if response.status_code == 403:
            raise RetrievalForbidden("retrieval rejected the internal request")
        if response.status_code >= 400 and response.status_code != 404:
            raise RetrievalUnavailable(
                f"retrieval returned HTTP {response.status_code}"
            )
        return response

    def close(self) -> None:
        self._client.close()


def _clean_filters(filters: dict[str, object]) -> dict[str, object]:
    return {key: value for key, value in filters.items() if key in _ALLOWED_FILTERS}


def _json_object(response: httpx.Response) -> dict[str, object]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise RetrievalUnavailable("retrieval returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise RetrievalUnavailable("retrieval returned an invalid response")
    return payload
