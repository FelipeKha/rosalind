"""HTTP client for the retrieval service.

Forwards the caller's bearer token so retrieval independently authenticates and
resolves the user's environment. The token is never logged or persisted.
"""

from __future__ import annotations

import httpx
from rosalind_contracts import RetrievalRequest, RetrievalResponse

from rosalind_rag.application.ports import (
    RetrievalForbidden,
    RetrievalUnavailable,
)

__all__ = ["HttpRetrievalClient"]


class HttpRetrievalClient:
    def __init__(
        self,
        *,
        base_url: str,
        timeout: float = 60.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not base_url:
            raise ValueError("retrieval url must not be empty")
        self._base_url = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=timeout)

    def search(self, token: str, request: RetrievalRequest) -> RetrievalResponse:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            response = self._client.post(
                f"{self._base_url}/v1/search",
                json=request.to_dict(),
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise RetrievalUnavailable("retrieval service is unreachable") from exc

        if response.status_code in (401, 403):
            raise RetrievalForbidden("retrieval rejected the request credentials")
        if response.status_code >= 400:
            raise RetrievalUnavailable(
                f"retrieval returned HTTP {response.status_code}"
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise RetrievalUnavailable("retrieval returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise RetrievalUnavailable("retrieval returned an invalid response")
        try:
            return RetrievalResponse.from_dict(payload)
        except ValueError as exc:
            raise RetrievalUnavailable("retrieval response is malformed") from exc

    def close(self) -> None:
        self._client.close()
