#!/usr/bin/env python3
"""Verify Bulwark health, the shared JMAP gateway, and the SSO route."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROOT_ENV = ROOT.parent / ".env"
BULWARK_ENV = ROOT / ".env"

SERVER_ID = "rosalind"

DEFAULTS = {
    "ROSALIND_JMAP_PUBLIC_URL": "http://127.0.0.1:8088",
}


def load_env() -> dict[str, str]:
    env = dict(os.environ)
    for path in (ROOT_ENV, BULWARK_ENV):
        if not path.exists():
            continue
        for raw_line in path.read_text().splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env.setdefault(key.strip(), value.strip().strip("\"'"))
    for key, value in DEFAULTS.items():
        env.setdefault(key, value)
    return env


def get_json(url: str, *, headers: dict[str, str] | None = None) -> dict:
    request = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def check_health(base_url: str) -> None:
    request = urllib.request.Request(f"{base_url}/api/health")
    with urllib.request.urlopen(request, timeout=15) as response:
        if response.status != 200:
            raise RuntimeError(f"health endpoint returned {response.status}")


def check_gateway(gateway_url: str) -> None:
    request = urllib.request.Request(f"{gateway_url.rstrip('/')}/healthz")
    with urllib.request.urlopen(request, timeout=15) as response:
        if response.status != 200:
            raise RuntimeError(f"gateway health returned {response.status}")


def check_login_config(base_url: str) -> None:
    config = get_json(f"{base_url}/api/config")
    if config.get("oauthOnly") is not True:
        raise RuntimeError("Bulwark is not in OAuth-only mode")
    if config.get("autoSsoEnabled") is not True:
        raise RuntimeError("Bulwark auto-SSO is not enabled")
    servers = config.get("jmapServers")
    if not isinstance(servers, list) or len(servers) != 1:
        raise RuntimeError(f"expected one JMAP server, got {servers!r}")
    server = servers[0]
    if not isinstance(server, dict) or server.get("id") != SERVER_ID:
        raise RuntimeError(f"unexpected JMAP server entry: {server!r}")


def check_oauth_metadata(base_url: str, server_id: str) -> None:
    metadata = get_json(f"{base_url}/api/auth/oauth/metadata?server_id={server_id}")
    issuer = metadata.get("issuer", "")
    if "realms/rosalind" not in issuer:
        raise RuntimeError(
            f"{server_id}: OAuth metadata issuer is not Keycloak: {issuer!r}"
        )


def check_sso_start(base_url: str, server_id: str) -> None:
    redirect_uri = f"{base_url}/en/auth/callback"
    payload = json.dumps(
        {
            "redirect_uri": redirect_uri,
            "locale": "en",
            "server_id": server_id,
            "remember": True,
        }
    ).encode()
    request = urllib.request.Request(
        f"{base_url}/api/auth/sso/start",
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Origin": base_url,
            "Referer": f"{base_url}/en/login",
        },
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        body = json.load(response)
    authorize_url = body.get("authorize_url", "")
    if "realms/rosalind" not in authorize_url:
        raise RuntimeError(
            f"{server_id}: SSO did not target Keycloak: {authorize_url!r}"
        )
    if "client_id=bulwark-webmail" not in authorize_url:
        raise RuntimeError(
            f"{server_id}: SSO used the wrong OAuth client: {authorize_url!r}"
        )


def main() -> int:
    env = load_env()
    base_url = env.get(
        "BULWARK_URL", f"http://127.0.0.1:{env.get('BULWARK_PORT', '8081')}"
    ).rstrip("/")
    gateway_url = env["ROSALIND_JMAP_PUBLIC_URL"].rstrip("/")

    print("Checking Bulwark health...")
    check_health(base_url)

    print("Checking JMAP gateway health...")
    check_gateway(gateway_url)

    print("Checking OAuth-only auto-SSO config...")
    check_login_config(base_url)

    print(f"Checking OAuth metadata for {SERVER_ID}...")
    check_oauth_metadata(base_url, SERVER_ID)
    print(f"Checking SSO start for {SERVER_ID}...")
    check_sso_start(base_url, SERVER_ID)

    print("Bulwark smoke test passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (urllib.error.URLError, ValueError, RuntimeError) as exc:
        print(f"Bulwark smoke test failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
