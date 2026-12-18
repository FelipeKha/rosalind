"""Keycloak authn contract for the MCP -> retrieval workload token."""

from __future__ import annotations

import base64
import json

import httpx

KEYCLOAK_REALM = "rosalind"
KEYCLOAK_ADMIN_USER = "admin"
KEYCLOAK_ADMIN_PASSWORD = "admin"  # nosec B105 - test-only bootstrap credential


def _keycloak_admin_token(host_url: str) -> str:
    response = httpx.post(
        f"{host_url}/realms/master/protocol/openid-connect/token",
        data={
            "client_id": "admin-cli",
            "grant_type": "password",
            "username": KEYCLOAK_ADMIN_USER,
            "password": KEYCLOAK_ADMIN_PASSWORD,
        },
        timeout=30.0,
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def _jwt_claims(token: str) -> dict[str, object]:
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))


def test_mcp_workload_token_has_retrieval_audience(keycloak_stack) -> None:
    host_url = keycloak_stack.host_url
    admin_token = _keycloak_admin_token(host_url)
    headers = {"Authorization": f"Bearer {admin_token}"}

    clients_response = httpx.get(
        f"{host_url}/admin/realms/{KEYCLOAK_REALM}/clients",
        params={"clientId": "rosalind-mcp-workload"},
        headers=headers,
        timeout=30.0,
    )
    assert clients_response.status_code == 200, clients_response.text
    clients = clients_response.json()
    assert len(clients) == 1
    client_uuid = clients[0]["id"]

    secret_response = httpx.post(
        f"{host_url}/admin/realms/{KEYCLOAK_REALM}/clients/{client_uuid}/client-secret",
        headers=headers,
        timeout=30.0,
    )
    assert secret_response.status_code == 200, secret_response.text
    client_secret = secret_response.json()["value"]

    token_response = httpx.post(
        f"{host_url}/realms/{KEYCLOAK_REALM}/protocol/openid-connect/token",
        data={
            "grant_type": "client_credentials",
            "client_id": "rosalind-mcp-workload",
            "client_secret": client_secret,
            "scope": "retrieval:internal",
        },
        timeout=30.0,
    )
    assert token_response.status_code == 200, token_response.text
    claims = _jwt_claims(token_response.json()["access_token"])

    audience = claims.get("aud") or []
    if isinstance(audience, str):
        audience = [audience]
    scopes = str(claims.get("scope") or "").split()

    assert "rosalind-retrieval" in audience
    assert "retrieval:internal" in scopes
