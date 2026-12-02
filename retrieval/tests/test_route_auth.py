from __future__ import annotations

from fastapi.routing import APIRoute

from rosalind_retrieval.adapters.inbound.http import deps
from rosalind_retrieval.adapters.inbound.http.app import app


def test_every_route_is_protected_or_public() -> None:
    unprotected: list[str] = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        if route.path in deps.PUBLIC_PATHS:
            continue
        guarded = any(
            dependency.call is deps.authenticate_request
            for dependency in route.dependant.dependencies
        )
        if not guarded:
            unprotected.append(route.path)

    assert unprotected == [], f"unprotected routes: {unprotected}"


def test_public_allowlist_is_explicit() -> None:
    assert deps.PUBLIC_PATHS == frozenset(
        {"/health", "/openapi.json", "/docs", "/redoc", "/docs/oauth2-redirect"}
    )
