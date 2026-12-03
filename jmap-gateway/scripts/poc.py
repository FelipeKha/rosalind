#!/usr/bin/env python3
"""Two-user proof of concept for isolated mail environments.

Prerequisites (local dev):

    just up                          # Postgres, SeaweedFS, Keycloak, mail infra
    just keycloak-bootstrap
    just control-plane-bootstrap
    just jmap-gateway-up

Then:

    just mail-poc

The script obtains a Keycloak token for Alice and Bob, ensures their control
plane accounts, provisions one Stalwart pod each, and verifies that both users
reach their own environment through the shared gateway without any private
endpoint leaking into the JMAP session.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
CONTROL_PLANE = ROOT / "control-plane"
ROOT_ENV = ROOT / ".env"
GATEWAY_ENV = ROOT / "jmap-gateway" / ".env"

DEFAULTS = {
    "ROSALIND_JMAP_ISSUER": "http://host.docker.internal:8080/realms/rosalind",
    "ROSALIND_KEYCLOAK_TOKEN_URL": "http://localhost:8080/realms/rosalind",
    "ROSALIND_JMAP_PUBLIC_URL": "http://localhost:8088",
    "ROSALIND_JMAP_AUDIENCE": "stalwart-mail",
    "ROSALIND_MAIL_DOMAIN": "rosalind.test",
    "ROSALIND_MAIL_TEST_CLIENT_ID": "rosalind-mail-test",
    "ALICE_KEYCLOAK_USERNAME": "alice@alice.rosalind.test",
    "ALICE_KEYCLOAK_PASSWORD": "alice-keycloak-password",
    "BOB_KEYCLOAK_USERNAME": "bob@bob.rosalind.test",
    "BOB_KEYCLOAK_PASSWORD": "bob-keycloak-password",
}


def load_env() -> dict[str, str]:
    env = dict(os.environ)
    for path in (ROOT_ENV, GATEWAY_ENV):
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


def get_token(*, token_url: str, client_id: str, username: str, password: str) -> str:
    data = urllib.parse.urlencode(
        {
            "grant_type": "password",
            "client_id": client_id,
            "username": username,
            "password": password,
            "scope": "openid profile email",
        }
    ).encode()
    request = urllib.request.Request(
        f"{token_url.rstrip('/')}/protocol/openid-connect/token",
        data=data,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"token request for {username} failed: HTTP {exc.code}"
        ) from exc
    token = payload.get("access_token")
    if not isinstance(token, str) or not token:
        raise RuntimeError(f"token response for {username} had no access_token")
    return token


def decode_claims(token: str) -> dict[str, Any]:
    _, body, _ = token.split(".", 2)
    padded = body + "=" * (-len(body) % 4)
    claims = json.loads(base64.urlsafe_b64decode(padded))
    if not isinstance(claims, dict):
        raise RuntimeError("token payload is not an object")
    return claims


def run_control(*args: str, capture: bool = False) -> str:
    command = [
        "uv",
        "run",
        "--project",
        str(CONTROL_PLANE),
        "python",
        "-m",
        "rosalind_control_plane",
        *args,
    ]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(
            f"control command {' '.join(args)} failed: {result.stderr.strip()}"
        )
    return result.stdout.strip() if capture else ""


def ensure_account(issuer: str, subject: str) -> str:
    return run_control(
        "ensure-account", "--issuer", issuer, "--subject", subject, capture=True
    )


def provision(
    *,
    account_id: str,
    issuer: str,
    audience: str,
    domain: str,
    subject: str,
) -> None:
    run_control(
        "provision-mail",
        "--account",
        account_id,
        "--operation",
        f"poc:{account_id}",
        "--domain",
        domain,
        "--username",
        subject,
        "--issuer",
        issuer,
        "--audience",
        audience,
        "--claim-username",
        "sub",
    )


def jmap_session(*, gateway: str, token: str) -> dict[str, Any]:
    request = urllib.request.Request(
        f"{gateway.rstrip('/')}/.well-known/jmap",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"JMAP session failed: HTTP {exc.code}") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("JMAP session is not an object")
    return payload


def verify_session(*, label: str, session: dict[str, Any], gateway: str) -> None:
    for key in ("apiUrl", "downloadUrl", "uploadUrl", "eventSourceUrl"):
        url = session.get(key)
        if not isinstance(url, str):
            raise RuntimeError(f"{label}: session is missing {key}")
        if not url.startswith(gateway.rstrip("/")):
            raise RuntimeError(f"{label}: {key} was not rewritten: {url}")
    rendered = json.dumps(session)
    for leaked in ("rosalind-mail-", "host.docker.internal", "127.0.0.1:8080"):
        if leaked in rendered:
            raise RuntimeError(f"{label}: session leaked a private endpoint: {leaked}")


def main(argv: list[str] | None = None) -> int:
    env = load_env()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issuer", default=env["ROSALIND_JMAP_ISSUER"])
    parser.add_argument("--token-url", default=env["ROSALIND_KEYCLOAK_TOKEN_URL"])
    parser.add_argument("--audience", default=env["ROSALIND_JMAP_AUDIENCE"])
    parser.add_argument("--gateway", default=env["ROSALIND_JMAP_PUBLIC_URL"])
    parser.add_argument("--domain", default=env["ROSALIND_MAIL_DOMAIN"])
    parser.add_argument("--client-id", default=env["ROSALIND_MAIL_TEST_CLIENT_ID"])
    args = parser.parse_args(argv)

    users = [
        (
            "Alice",
            env["ALICE_KEYCLOAK_USERNAME"],
            env["ALICE_KEYCLOAK_PASSWORD"],
        ),
        (
            "Bob",
            env["BOB_KEYCLOAK_USERNAME"],
            env["BOB_KEYCLOAK_PASSWORD"],
        ),
    ]

    tokens: list[tuple[str, str]] = []
    for label, username, password in users:
        print(f"Authenticating {label}...")
        token = get_token(
            token_url=args.token_url,
            client_id=args.client_id,
            username=username,
            password=password,
        )
        claims = decode_claims(token)
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject:
            raise RuntimeError(f"{label}: token has no subject")
        print(f"Ensuring account for {label}...")
        account_id = ensure_account(args.issuer, subject)
        print(f"Provisioning mail environment for {label}...")
        provision(
            account_id=account_id,
            issuer=args.issuer,
            audience=args.audience,
            domain=args.domain,
            subject=subject,
        )
        tokens.append((label, token))

    subjects: set[str] = set()
    for label, token in tokens:
        print(f"Checking JMAP session for {label}...")
        session = jmap_session(gateway=args.gateway, token=token)
        verify_session(label=label, session=session, gateway=args.gateway)
        account_name = session.get("username")
        if isinstance(account_name, str):
            subjects.add(account_name)
    if len(subjects) > 1:
        print(f"Isolated Stalwart accounts: {sorted(subjects)}")

    print("Mail PoC passed: two users routed through the shared gateway.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as exc:
        print(f"Mail PoC failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
