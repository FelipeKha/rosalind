from __future__ import annotations

import time
import uuid

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from rosalind_contracts import (
    INTERNAL_CONTEXT_HEADER,
    SCOPE_EMAIL_READ,
    SCOPE_EMAIL_SEARCH,
    InternalContext,
)
from rosalind_identity import VerifiedToken

from rosalind_retrieval.adapters.inbound.http import deps
from rosalind_retrieval.adapters.inbound.http.app import create_app
from rosalind_retrieval.adapters.outbound.auth.internal import (
    InternalAssertionVerifier,
)
from rosalind_retrieval.config import Settings
from rosalind_retrieval.domain.email import EmailContent
from rosalind_retrieval.domain.search import SearchMode, SearchResponse

ISSUER = "rosalind-mcp"
AUDIENCE = "rosalind-retrieval"
ACCOUNT_ID = uuid.uuid4()
CONNECTION_ID = uuid.uuid4()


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


def _assertion(private_pem: bytes, scopes: set[str]) -> str:
    now = int(time.time())
    context = InternalContext(
        account_id=str(ACCOUNT_ID),
        keycloak_subject="subject-1",
        connection_id=str(CONNECTION_ID),
        oauth_client_id="rosalind-mcp",
        scopes=frozenset(scopes),
        request_id=str(uuid.uuid4()),
        issued_at=now,
        expires_at=now + 60,
    )
    claims = context.to_claims()
    claims.update({"iss": ISSUER, "aud": AUDIENCE, "sub": str(ACCOUNT_ID)})
    return jwt.encode(claims, private_pem, algorithm="RS256")


class FakeWorkloadVerifier:
    def verify(self, token: str) -> VerifiedToken | None:
        return VerifiedToken(issuer="issuer", subject="rosalind-mcp-workload")


class FakeGrantChecker:
    def __init__(self, active: bool = True) -> None:
        self._active = active

    def is_active(self, connection_id: uuid.UUID, account_id: uuid.UUID) -> bool:
        return self._active


class FakeSearchService:
    def search_for_account(
        self, account_id: uuid.UUID, request: object
    ) -> SearchResponse:
        return SearchResponse(
            request_id=uuid.uuid4(),
            environment_id=uuid.uuid4(),
            mode_effective=SearchMode.LEXICAL,
            results=(),
            applied_filters={},
            warnings=(),
            next_cursor=None,
            total_estimate=0,
        )


class FakeEmailService:
    def get_email(
        self, account_id: uuid.UUID, resource_id: uuid.UUID
    ) -> EmailContent | None:
        return EmailContent(
            resource_id=resource_id,
            thread_id=None,
            source_account_id=uuid.uuid4(),
            subject="Invoice",
            sender="a@example.test",
            recipients=("b@example.test",),
            sent_at=None,
            body_text="body",
            truncated=False,
        )


def _settings() -> Settings:
    return Settings(
        internal_auth_enabled=True,
        enforce_connector_grant=True,
        internal_issuer=ISSUER,
        internal_audience=AUDIENCE,
    )


def _client(
    monkeypatch: pytest.MonkeyPatch,
    *,
    public_pem: str,
    grant_active: bool,
) -> TestClient:
    monkeypatch.setattr(deps, "get_settings", lambda: _settings())
    monkeypatch.setattr(deps, "get_workload_verifier", lambda: FakeWorkloadVerifier())
    monkeypatch.setattr(
        deps,
        "get_internal_assertion_verifier",
        lambda: InternalAssertionVerifier(
            issuer=ISSUER, audience=AUDIENCE, public_key=public_pem
        ),
    )
    monkeypatch.setattr(
        deps, "get_connector_grant_checker", lambda: FakeGrantChecker(grant_active)
    )
    app = create_app()
    app.dependency_overrides[deps.get_search_service] = lambda: FakeSearchService()
    app.dependency_overrides[deps.get_email_content_service] = lambda: (
        FakeEmailService()
    )
    return TestClient(app)


def _headers(assertion: str) -> dict[str, str]:
    return {
        "Authorization": "Bearer workload",
        INTERNAL_CONTEXT_HEADER: assertion,
    }


def test_internal_search_requires_assertion_and_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    private_pem, public_pem = _keys()
    with _client(monkeypatch, public_pem=public_pem, grant_active=True) as client:
        missing = client.post("/internal/v1/emails/search", json={"query": "x"})
        assert missing.status_code == 401

        forbidden = client.post(
            "/internal/v1/emails/search",
            json={"query": "x"},
            headers=_headers(_assertion(private_pem, {SCOPE_EMAIL_READ})),
        )
        assert forbidden.status_code == 403

        allowed = client.post(
            "/internal/v1/emails/search",
            json={"query": "x"},
            headers=_headers(_assertion(private_pem, {SCOPE_EMAIL_SEARCH})),
        )
        assert allowed.status_code == 200


def test_internal_get_requires_read_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    private_pem, public_pem = _keys()
    with _client(monkeypatch, public_pem=public_pem, grant_active=True) as client:
        forbidden = client.get(
            f"/internal/v1/emails/{uuid.uuid4()}",
            headers=_headers(_assertion(private_pem, {SCOPE_EMAIL_SEARCH})),
        )
        assert forbidden.status_code == 403

        allowed = client.get(
            f"/internal/v1/emails/{uuid.uuid4()}",
            headers=_headers(_assertion(private_pem, {SCOPE_EMAIL_READ})),
        )
        assert allowed.status_code == 200


def test_revoked_grant_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    private_pem, public_pem = _keys()
    with _client(monkeypatch, public_pem=public_pem, grant_active=False) as client:
        response = client.post(
            "/internal/v1/emails/search",
            json={"query": "x"},
            headers=_headers(_assertion(private_pem, {SCOPE_EMAIL_SEARCH})),
        )
        assert response.status_code == 403
