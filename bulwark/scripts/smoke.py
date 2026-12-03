#!/usr/bin/env python3
"""Verify Bulwark health, JMAP reachability and both SSO routes."""

from __future__ import annotations

import base64
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROOT_ENV = ROOT.parent / ".env"
BULWARK_ENV = ROOT / ".env"
EMAIL_ENV = ROOT.parent / "email-server" / ".env"

DEFAULTS = {
    "ALICE_EMAIL": "alice@alice.rosalind.test",
    "ALICE_PASSWORD": "alice-dev-password",
    "BOB_EMAIL": "bob@bob.rosalind.test",
    "BOB_PASSWORD": "bob-dev-password",
    "MAIL_ALICE_HTTP_PORT": "8180",
    "MAIL_BOB_HTTP_PORT": "8181",
}


def load_env() -> dict[str, str]:
    env = dict(os.environ)
    for path in (ROOT_ENV, BULWARK_ENV, EMAIL_ENV):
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


def check_jmap(url: str, email: str, password: str) -> None:
    token = base64.b64encode(f"{email}:{password}".encode()).decode("ascii")
    session = get_json(
        f"{url.rstrip('/')}/.well-known/jmap",
        headers={"Authorization": f"Basic {token}"},
    )
    if not isinstance(session.get("capabilities"), dict):
        raise RuntimeError(f"JMAP session missing capabilities at {url}")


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

    print("Checking Bulwark health...")
    check_health(base_url)

    print("Checking browser-facing JMAP sessions...")
    check_jmap(
        f"http://127.0.0.1:{env['MAIL_ALICE_HTTP_PORT']}",
        env["ALICE_EMAIL"],
        env["ALICE_PASSWORD"],
    )
    check_jmap(
        f"http://127.0.0.1:{env['MAIL_BOB_HTTP_PORT']}",
        env["BOB_EMAIL"],
        env["BOB_PASSWORD"],
    )

    for server_id in ("alice", "bob"):
        print(f"Checking OAuth metadata for {server_id}...")
        check_oauth_metadata(base_url, server_id)
        print(f"Checking SSO start for {server_id}...")
        check_sso_start(base_url, server_id)

    print("Bulwark smoke test passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (urllib.error.URLError, ValueError, RuntimeError) as exc:
        print(f"Bulwark smoke test failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
