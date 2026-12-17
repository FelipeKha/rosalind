from __future__ import annotations

from starlette.testclient import TestClient

from rosalind_mcp.adapters.inbound.http.app import create_app
from rosalind_mcp.config import Settings


def test_protected_resource_metadata_lists_email_scopes() -> None:
    config = Settings(
        auth_enabled=True,
        public_url="https://mcp.rosalind.test",
        keycloak_url="https://auth.rosalind.test",
        keycloak_realm="rosalind",
    )
    app = create_app(config)

    with TestClient(app) as client:
        response = client.get("/.well-known/oauth-protected-resource")

    assert response.status_code == 200
    payload = response.json()
    assert payload["resource"] == "https://mcp.rosalind.test/"
    assert payload["authorization_servers"] == [
        "https://auth.rosalind.test/realms/rosalind"
    ]
    assert payload["scopes_supported"] == ["email:search", "email:read"]
    assert payload["bearer_methods_supported"] == ["header"]
