"""Thin async wrapper around an HTTP client for upstream Stalwart calls."""

from __future__ import annotations

from collections.abc import Mapping

import httpx

__all__ = ["UpstreamProxy"]


class UpstreamProxy:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def request(
        self,
        *,
        method: str,
        url: str,
        headers: Mapping[str, str],
        content: bytes | None = None,
        params: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        return await self._client.request(
            method,
            url,
            headers=dict(headers),
            content=content,
            params=params,
        )

    async def stream(
        self,
        *,
        method: str,
        url: str,
        headers: Mapping[str, str],
        params: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        request = self._client.build_request(
            method, url, headers=dict(headers), params=params
        )
        return await self._client.send(request, stream=True)

    async def aclose(self) -> None:
        await self._client.aclose()
