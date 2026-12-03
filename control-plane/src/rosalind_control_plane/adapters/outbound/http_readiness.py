"""HTTP readiness probe for a provisioned Stalwart environment."""

from __future__ import annotations

import urllib.error
import urllib.request

__all__ = ["HttpReadinessProbe"]


class HttpReadinessProbe:
    def __init__(self, *, path: str = "/healthz/live", timeout: float = 5.0) -> None:
        self._path = path
        self._timeout = timeout

    def is_ready(self, private_endpoint: str) -> bool:
        url = f"{private_endpoint.rstrip('/')}{self._path}"
        try:
            request = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                return 200 <= int(response.status) < 300
        except urllib.error.URLError, OSError, ValueError:
            return False
