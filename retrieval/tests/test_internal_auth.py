from __future__ import annotations

import time
import uuid

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from rosalind_contracts import SCOPE_EMAIL_READ, SCOPE_EMAIL_SEARCH, InternalContext

from rosalind_retrieval.adapters.inbound.http.deps import require_scope
from rosalind_retrieval.adapters.outbound.auth.internal import (
    InternalAssertionError,
    InternalAssertionVerifier,
)

ISSUER = "rosalind-mcp"
AUDIENCE = "rosalind-retrieval"


def _keys() -> tuple[bytes, str]:
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_pem = private.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return private_pem, public_pem.decode()


def _claims(**overrides: object) -> dict[str, object]:
    now = int(time.time())
    context = InternalContext(
        account_id=str(uuid.uuid4()),
        keycloak_subject="subject-1",
        connection_id=str(uuid.uuid4()),
        oauth_client_id="rosalind-mcp",
        scopes=frozenset({SCOPE_EMAIL_SEARCH}),
        request_id=str(uuid.uuid4()),
        issued_at=now,
        expires_at=now + 60,
    )
    claims = context.to_claims()
    claims.update({"iss": ISSUER, "aud": AUDIENCE, "sub": context.account_id})
    claims.update(overrides)
    return claims


def _token(private_pem: bytes, claims: dict[str, object]) -> str:
    return jwt.encode(claims, private_pem, algorithm="RS256")


def _verifier(public_pem: str, *, max_ttl: int = 120) -> InternalAssertionVerifier:
    return InternalAssertionVerifier(
        issuer=ISSUER,
        audience=AUDIENCE,
        public_key=public_pem,
        max_ttl_seconds=max_ttl,
    )


def test_valid_assertion_round_trips() -> None:
    private_pem, public_pem = _keys()
    token = _token(private_pem, _claims())

    context = _verifier(public_pem).verify(token)

    assert context.has_scope(SCOPE_EMAIL_SEARCH)
    assert context.oauth_client_id == "rosalind-mcp"


def test_wrong_audience_is_rejected() -> None:
    private_pem, public_pem = _keys()
    token = _token(private_pem, _claims(aud="rosalind"))

    with pytest.raises(InternalAssertionError):
        _verifier(public_pem).verify(token)


def test_wrong_issuer_is_rejected() -> None:
    private_pem, public_pem = _keys()
    token = _token(private_pem, _claims(iss="someone-else"))

    with pytest.raises(InternalAssertionError):
        _verifier(public_pem).verify(token)


def test_expired_assertion_is_rejected() -> None:
    private_pem, public_pem = _keys()
    now = int(time.time())
    token = _token(private_pem, _claims(iat=now - 200, exp=now - 100))

    with pytest.raises(InternalAssertionError):
        _verifier(public_pem).verify(token)


def test_excessive_lifetime_is_rejected() -> None:
    private_pem, public_pem = _keys()
    now = int(time.time())
    token = _token(private_pem, _claims(iat=now, exp=now + 60))

    with pytest.raises(InternalAssertionError):
        _verifier(public_pem, max_ttl=10).verify(token)


def test_unknown_scope_is_rejected() -> None:
    private_pem, public_pem = _keys()
    token = _token(private_pem, _claims(scopes=[SCOPE_EMAIL_SEARCH, "documents:read"]))

    with pytest.raises(InternalAssertionError):
        _verifier(public_pem).verify(token)


def test_require_scope_raises_insufficient_scope() -> None:
    context = InternalContext.from_claims(_claims())
    require_scope(context, SCOPE_EMAIL_SEARCH)
    with pytest.raises(HTTPException) as raised:
        require_scope(context, SCOPE_EMAIL_READ)
    assert raised.value.status_code == 403
