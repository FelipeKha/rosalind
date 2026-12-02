"""OAuth 2.0 Client Credentials token provider for background workloads.

Each workload uses its own Keycloak client. Tokens are cached until shortly
before expiry so the worker does not call the token endpoint per request. This
adapter supports client-secret authentication for local development; production
should prefer a private-key JWT client authenticator.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

import httpx

__all__ = ["ClientCredentialsTokenProvider", "ServiceTokenError"]


class ServiceTokenError(RuntimeError):
    """The service could not obtain a valid access token."""


class ClientCredentialsTokenProvider:
    def __init__(
        self,
        *,
        token_url: str,
        client_id: str,
        client_secret: str,
        scope: str | None = None,
        leeway_seconds: int = 30,
        timeout_seconds: float = 10.0,
        http_client: httpx.Client | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not token_url:
            raise ValueError("token_url must not be empty")
        if not client_id:
            raise ValueError("client_id must not be empty")
        self._token_url = token_url
        self._client_id = client_id
        self._client_secret = client_secret
        self._scope = scope
        self._leeway = leeway_seconds
        self._client = http_client or httpx.Client(timeout=timeout_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        self._token: str | None = None
        self._expires_at = 0.0

    @classmethod
    def for_issuer(
        cls,
        *,
        issuer: str,
        client_id: str,
        client_secret: str,
        scope: str | None = None,
        **kwargs: Any,
    ) -> ClientCredentialsTokenProvider:
        token_url = f"{issuer.rstrip('/')}/protocol/openid-connect/token"
        return cls(
            token_url=token_url,
            client_id=client_id,
            client_secret=client_secret,
            scope=scope,
            **kwargs,
        )

    def get_token(self) -> str:
        with self._lock:
            now = self._clock()
            if self._token is not None and now < self._expires_at - self._leeway:
                return self._token

            token, expires_in = self._request_token()
            self._token = token
            self._expires_at = now + expires_in
            return token

    def _request_token(self) -> tuple[str, float]:
        data = {
            "grant_type": "client_credentials",
            "client_id": self._client_id,
            "client_secret": self._client_secret,
        }
        if self._scope:
            data["scope"] = self._scope

        try:
            response = self._client.post(self._token_url, data=data)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ServiceTokenError("service token request failed") from exc

        access_token = payload.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise ServiceTokenError("token response did not contain an access token")

        expires_in = payload.get("expires_in", 60)
        if not isinstance(expires_in, (int, float)) or expires_in <= 0:
            expires_in = 60
        return access_token, float(expires_in)
