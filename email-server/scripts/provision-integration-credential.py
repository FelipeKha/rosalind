#!/usr/bin/env python3
"""Provision a narrowed, read-only Stalwart app password for Rosalind.

The credential is created for the profile account (Alice by default) with a
``Replace`` permission set containing only ``authenticate`` and the JMAP mail
read permissions the source-integration connector needs. The secret is written
to the target ``.env`` file (mode 600) and is never printed.

Usage:
    python3 scripts/provision-integration-credential.py \
        [--profile alice] [--output ../source-integration/.env]
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = ROOT.parent / "source-integration" / ".env"
DESCRIPTION = "rosalind-source-integration-readonly"

DEFAULTS = {
    "ALICE_DOMAIN": "alice.rosalind.test",
    "ALICE_USER": "alice",
    "ALICE_PASSWORD": "alice-dev-password",
    "MAIL_ALICE_HTTP_PORT": "8180",
    "BOB_DOMAIN": "bob.rosalind.test",
    "BOB_USER": "bob",
    "BOB_PASSWORD": "bob-dev-password",
    "MAIL_BOB_HTTP_PORT": "8181",
}

READ_PERMISSIONS = {
    "authenticate": True,
    "jmapEmailGet": True,
    "jmapEmailChanges": True,
    "jmapEmailQuery": True,
    "jmapEmailQueryChanges": True,
    "jmapMailboxGet": True,
    "jmapMailboxChanges": True,
    "jmapThreadGet": True,
    "jmapBlobGet": True,
}


def load_env() -> dict[str, str]:
    env = dict(os.environ)
    env_file = ROOT / ".env"
    if env_file.exists():
        for raw_line in env_file.read_text().splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env.setdefault(key.strip(), value.strip().strip("\"'"))
    for key, value in DEFAULTS.items():
        env.setdefault(key, value)
    return env


def _auth_header(username: str, password: str) -> str:
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return f"Basic {token}"


def _request(
    method: str,
    url: str,
    *,
    username: str,
    password: str,
    body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": _auth_header(username, password),
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise SystemExit(f"HTTP {exc.code} from {url}: {detail[:300]}") from exc


def _jmap(
    api_url: str,
    *,
    username: str,
    password: str,
    calls: list[list[Any]],
    using: list[str],
) -> list[list[Any]]:
    payload = _request(
        "POST",
        api_url,
        username=username,
        password=password,
        body={"using": using, "methodCalls": calls},
    )
    return payload.get("methodResponses", [])


def _write_env(output: Path, *, base_url: str, username: str, secret: str) -> None:
    lines: list[str] = []
    if output.exists():
        lines = [
            line
            for line in output.read_text().splitlines()
            if not line.startswith(
                (
                    "ROSALIND_SI_JMAP_BASE_URL=",
                    "ROSALIND_SI_JMAP_USERNAME=",
                    "ROSALIND_SI_JMAP_PASSWORD=",
                )
            )
        ]
    lines.extend(
        [
            f"ROSALIND_SI_JMAP_BASE_URL={base_url}",
            f"ROSALIND_SI_JMAP_USERNAME={username}",
            f"ROSALIND_SI_JMAP_PASSWORD={secret}",
        ]
    )
    output.write_text("\n".join(lines) + "\n")
    os.chmod(output, 0o600)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=["alice", "bob"], default="alice")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--base-url", default=None)
    args = parser.parse_args()

    env = load_env()
    prefix = args.profile.upper()
    domain = env[f"{prefix}_DOMAIN"]
    user = env[f"{prefix}_USER"]
    password = env[f"{prefix}_PASSWORD"]
    username = f"{user}@{domain}"
    base_url = args.base_url or f"http://127.0.0.1:{env[f'MAIL_{prefix}_HTTP_PORT']}"

    session = _request(
        "GET",
        f"{base_url}/.well-known/jmap",
        username=username,
        password=password,
    )
    mail = "urn:ietf:params:jmap:mail"
    account_id = (session.get("primaryAccounts") or {}).get(mail)
    if not account_id:
        raise SystemExit("session does not expose a JMAP mail account")

    api_url = f"{base_url}/jmap/"
    using = ["urn:ietf:params:jmap:core", "urn:stalwart:jmap"]

    # Best-effort: remove a previous Rosalind credential by description.
    responses = _jmap(
        api_url,
        username=username,
        password=password,
        calls=[["x:AppPassword/get", {"accountId": account_id, "ids": None}, "c0"]],
        using=using,
    )
    for name, payload, _ in responses:
        if name != "x:AppPassword/get":
            continue
        doomed = [
            item["id"]
            for item in payload.get("list", [])
            if isinstance(item, dict) and item.get("description") == DESCRIPTION
        ]
        if doomed:
            _jmap(
                api_url,
                username=username,
                password=password,
                calls=[
                    [
                        "x:AppPassword/set",
                        {"accountId": account_id, "destroy": doomed},
                        "c0",
                    ]
                ],
                using=using,
            )

    responses = _jmap(
        api_url,
        username=username,
        password=password,
        calls=[
            [
                "x:AppPassword/set",
                {
                    "accountId": account_id,
                    "create": {
                        "new1": {
                            "description": DESCRIPTION,
                            "permissions": {
                                "@type": "Replace",
                                "permissions": READ_PERMISSIONS,
                            },
                        }
                    },
                },
                "c0",
            ]
        ],
        using=using,
    )
    name, payload, _ = responses[0]
    if name == "error":
        raise SystemExit(f"could not create credential: {payload}")
    created = payload.get("created") or {}
    if "new1" not in created:
        raise SystemExit(f"could not create credential: {payload}")

    _write_env(
        args.output,
        base_url=base_url,
        username=username,
        secret=created["new1"]["secret"],
    )
    print(f"created read-only credential id={created['new1']['id']}")
    print(f"wrote JMAP credential to {args.output} (mode 600); secret not printed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
