"""Header hygiene and JMAP URL rewriting.

Private Stalwart endpoints must never reach the browser. Session discovery
returns absolute upstream URLs, so they are rebased onto the gateway's public
base. Inbound forwarding/tenant headers are dropped and canonical values are
supplied by the gateway.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit, urlunsplit

__all__ = [
    "rebase_url",
    "response_headers",
    "rewrite_session",
    "strip_request_headers",
]

_SESSION_URL_KEYS = ("apiUrl", "downloadUrl", "uploadUrl", "eventSourceUrl")

_HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailer",
        "trailers",
        "transfer-encoding",
        "upgrade",
    }
)

_DROP_REQUEST_EXACT = frozenset({"host", "cookie", "forwarded"})
_DROP_REQUEST_PREFIXES = (
    "x-forwarded-",
    "x-real-ip",
    "x-rosalind-",
    "x-tenant",
    "x-environment",
)

_DROP_RESPONSE = _HOP_BY_HOP | frozenset(
    {"set-cookie", "content-length", "content-encoding", "transfer-encoding"}
)


def strip_request_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """Drop hop-by-hop, forwarding and tenant headers from a client request."""
    result: dict[str, str] = {}
    for name, value in headers.items():
        lowered = name.lower()
        if lowered in _HOP_BY_HOP or lowered in _DROP_REQUEST_EXACT:
            continue
        if any(lowered.startswith(prefix) for prefix in _DROP_REQUEST_PREFIXES):
            continue
        result[name] = value
    return result


def response_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """Drop hop-by-hop/cookie/compression headers from an upstream response."""
    return {
        name: value
        for name, value in headers.items()
        if name.lower() not in _DROP_RESPONSE
    }


def rebase_url(url: str, public_url: str) -> str:
    """Replace a URL's scheme/host with the public gateway origin."""
    target = urlsplit(url)
    base = urlsplit(public_url)
    if not target.scheme and not target.netloc:
        return url
    return urlunsplit(
        (base.scheme, base.netloc, target.path, target.query, target.fragment)
    )


def rewrite_session(session: Mapping[str, Any], public_url: str) -> dict[str, Any]:
    """Rebase the JMAP session's absolute URLs onto the public gateway."""
    rewritten = dict(session)
    for key in _SESSION_URL_KEYS:
        value = rewritten.get(key)
        if isinstance(value, str):
            rewritten[key] = rebase_url(value, public_url)
    return rewritten
