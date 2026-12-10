from __future__ import annotations

from fastapi.routing import APIRoute

from rosalind_retrieval.adapters.inbound.http import deps
from rosalind_retrieval.adapters.inbound.http.app import app


def _expected_guard(path: str) -> object:
    if path.startswith("/internal/"):
        return deps.require_internal_context
    return deps.authenticate_request


def test_every_route_is_protected_or_public() -> None:
    unprotected: list[str] = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        if route.path in deps.PUBLIC_PATHS:
            continue
        expected = _expected_guard(route.path)
        guarded = any(
            dependency.call is expected for dependency in route.dependant.dependencies
        )
        if not guarded:
            unprotected.append(route.path)

    assert unprotected == [], f"unprotected routes: {unprotected}"


def test_public_allowlist_is_explicit() -> None:
    assert deps.PUBLIC_PATHS == frozenset(
        {"/health", "/openapi.json", "/docs", "/redoc", "/docs/oauth2-redirect"}
    )


def test_internal_routes_do_not_use_user_auth() -> None:
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        if not route.path.startswith("/internal/"):
            continue
        calls = {dependency.call for dependency in route.dependant.dependencies}
        assert deps.authenticate_request not in calls
        assert deps.require_internal_context in calls
