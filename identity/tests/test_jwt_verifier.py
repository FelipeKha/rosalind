from __future__ import annotations

import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from rosalind_identity.adapters.outbound.oidc.jwt import OIDCJWKSVerifier

ISSUER = "https://keycloak.test/realms/rosalind"
AUDIENCE = "rosalind"


class FakeJWKS:
    def __init__(self, public_key: object) -> None:
        self._key = public_key

    def get_signing_key_from_jwt(self, token: str) -> SimpleNamespace:
        return SimpleNamespace(key=self._key)


@pytest.fixture(scope="module")
def keypair() -> tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey]:
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private, private.public_key()


def _verifier(public_key: object, *, leeway: int = 0) -> OIDCJWKSVerifier:
    return OIDCJWKSVerifier(
        issuer=ISSUER,
        audience=AUDIENCE,
        leeway_seconds=leeway,
        jwks_client=FakeJWKS(public_key),
    )


def _token(private_key: rsa.RSAPrivateKey, **overrides: object) -> str:
    claims: dict[str, object] = {
        "iss": ISSUER,
        "sub": "user-123",
        "aud": AUDIENCE,
        "exp": int(time.time()) + 60,
        "azp": "rosalind-web",
        "scope": "openid rag:query retrieval:search",
    }
    claims.update(overrides)
    return jwt.encode(claims, private_key, algorithm="RS256")


def test_valid_token_returns_verified_claims(
    keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
) -> None:
    private, public = keypair
    verified = _verifier(public).verify(_token(private))

    assert verified is not None
    assert verified.issuer == ISSUER
    assert verified.subject == "user-123"
    assert verified.client_id == "rosalind-web"
    assert verified.audiences == (AUDIENCE,)
    assert verified.scopes == {"openid", "rag:query", "retrieval:search"}


def test_wrong_audience_is_rejected(
    keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
) -> None:
    private, public = keypair
    assert _verifier(public).verify(_token(private, aud="other-api")) is None


def test_wrong_issuer_is_rejected(
    keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
) -> None:
    private, public = keypair
    token = _token(private, iss="https://untrusted.test/realms/rosalind")
    assert _verifier(public).verify(token) is None


def test_expired_token_is_rejected(
    keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
) -> None:
    private, public = keypair
    token = _token(private, exp=int(time.time()) - 3600)
    assert _verifier(public).verify(token) is None


def test_missing_subject_is_rejected(
    keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
) -> None:
    private, public = keypair
    token = jwt.encode(
        {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "exp": int(time.time()) + 60,
        },
        private,
        algorithm="RS256",
    )
    assert _verifier(public).verify(token) is None


def test_missing_audience_is_rejected(
    keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
) -> None:
    private, public = keypair
    token = jwt.encode(
        {
            "iss": ISSUER,
            "sub": "user-123",
            "exp": int(time.time()) + 60,
        },
        private,
        algorithm="RS256",
    )
    assert _verifier(public).verify(token) is None


def test_bad_signature_is_rejected(
    keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
) -> None:
    _, public = keypair
    other_private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert _verifier(public).verify(_token(other_private)) is None


def test_multiple_audiences_are_accepted(
    keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
) -> None:
    private, public = keypair
    token = _token(private, aud=["other-api", AUDIENCE])
    verified = _verifier(public).verify(token)
    assert verified is not None
    assert verified.audiences == ("other-api", AUDIENCE)
