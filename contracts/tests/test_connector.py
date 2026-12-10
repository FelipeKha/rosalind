from __future__ import annotations

import uuid

import pytest

from rosalind_contracts.connector import (
    SCOPE_EMAIL_READ,
    SCOPE_EMAIL_SEARCH,
    InternalContext,
    has_scope,
)
from rosalind_contracts.events import ContractError


def _context(**overrides: object) -> InternalContext:
    values: dict[str, object] = {
        "account_id": str(uuid.uuid4()),
        "keycloak_subject": "subject-1",
        "connection_id": str(uuid.uuid4()),
        "oauth_client_id": "rosalind-mcp",
        "scopes": frozenset({SCOPE_EMAIL_SEARCH, SCOPE_EMAIL_READ}),
        "request_id": str(uuid.uuid4()),
        "issued_at": 100,
        "expires_at": 160,
    }
    values.update(overrides)
    return InternalContext(**values)  # type: ignore[arg-type]


def test_context_round_trips_through_claims() -> None:
    context = _context()
    restored = InternalContext.from_claims(context.to_claims())
    assert restored == context


def test_context_scopes_are_sorted_on_the_wire() -> None:
    claims = _context().to_claims()
    assert claims["scopes"] == [SCOPE_EMAIL_READ, SCOPE_EMAIL_SEARCH]


def test_unknown_scope_is_rejected() -> None:
    claims = _context().to_claims()
    claims["scopes"] = [SCOPE_EMAIL_SEARCH, "documents:read"]
    with pytest.raises(ContractError):
        InternalContext.from_claims(claims)


def test_unsupported_version_is_rejected() -> None:
    claims = _context().to_claims()
    claims["v"] = 999
    with pytest.raises(ContractError):
        InternalContext.from_claims(claims)


def test_expiry_must_be_after_issue() -> None:
    with pytest.raises(ContractError):
        _context(issued_at=200, expires_at=200)


def test_identifiers_must_be_uuids() -> None:
    with pytest.raises(ContractError):
        _context(account_id="not-a-uuid")


def test_has_scope_is_exact() -> None:
    scopes = frozenset({SCOPE_EMAIL_SEARCH})
    assert has_scope(scopes, SCOPE_EMAIL_SEARCH)
    assert not has_scope(scopes, SCOPE_EMAIL_READ)
    assert not has_scope(scopes, "email")
