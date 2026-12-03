#!/usr/bin/env python3
"""Create a Keycloak OpenID Connect directory in Stalwart.

This is an opt-in proof-of-concept helper for the mail SSO milestone. It uses
Stalwart's JMAP management API to create (or update) a ``Directory`` of type
``Oidc`` and set it as the default ``Authentication.directoryId``.

Run it inside the mail network (or from a host that can reach the target
Stalwart recovery instance). It does not change mailbox provisioning: accounts
must still exist before first sign-in unless Stalwart's JIT provisioning is
acceptable.

Example (recovery instance reachable at localhost:8080):

    python3 scripts/stalwart-oidc.py \
        --url http://localhost:8080 \
        --user admin --password "$STALWART_RECOVERY_PASSWORD" \
        --issuer-url http://host.docker.internal:8080/realms/rosalind \
        --username-domain alice.rosalind.test \
        --audience stalwart-mail

Use ``--dry-run`` to print the JMAP payloads without calling the server.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request

_USING = ["urn:ietf:params:jmap:core", "urn:stalwart:jmap"]


def directory_object(
    *,
    issuer_url: str,
    username_domain: str,
    audience: str,
    description: str,
) -> dict[str, object]:
    return {
        "@type": "Oidc",
        "description": description,
        "issuerUrl": issuer_url,
        "claimUsername": "preferred_username",
        "usernameDomain": username_domain,
        "acceptedAudiences": {audience: True},
        # Compatibility: accept tokens that carry no interoperable mail scope.
        "unscopedTokens": "interoperable",
        "skipAudienceValidation": False,
        "allowIdTokenClaims": False,
    }


def authentication_update(directory_id: str) -> dict[str, object]:
    return {"update": {"singleton": {"directoryId": directory_id}}}


class JmapClient:
    def __init__(self, *, url: str, user: str, password: str) -> None:
        self._url = url.rstrip("/") + "/jmap/"
        token = base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
        self._authorization = f"Basic {token}"

    def call(self, calls: list[list[object]]) -> list[object]:
        payload = {"methodCalls": calls, "using": _USING}
        request = urllib.request.Request(
            self._url,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": self._authorization,
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = json.load(response)
        except (urllib.error.URLError, ValueError) as exc:
            raise RuntimeError(f"JMAP request failed: {exc}") from exc

        responses = body.get("methodResponses")
        if not isinstance(responses, list) or not responses:
            raise RuntimeError("JMAP response did not contain methodResponses")
        first = responses[0]
        if isinstance(first, list) and first[0] == "error":
            raise RuntimeError(f"JMAP error: {first[1]}")
        return responses


def find_directory(client: JmapClient, description: str) -> str | None:
    queried = client.call([["x:Directory/query", {}, "c0"]])
    ids = _argument(queried).get("ids")
    if not isinstance(ids, list) or not ids:
        return None

    fetched = client.call([["x:Directory/get", {"ids": ids}, "c0"]])
    entries = _argument(fetched).get("list")
    if not isinstance(entries, list):
        return None
    for entry in entries:
        if isinstance(entry, dict) and entry.get("description") == description:
            identifier = entry.get("id")
            if isinstance(identifier, str):
                return identifier
    return None


def _argument(responses: list[object]) -> dict[str, object]:
    first = responses[0]
    if not isinstance(first, list) or len(first) < 2 or not isinstance(first[1], dict):
        raise RuntimeError("unexpected JMAP method response")
    return first[1]


def ensure_directory(
    client: JmapClient,
    *,
    description: str,
    directory: dict[str, object],
) -> str:
    existing = find_directory(client, description)
    if existing is not None:
        return existing

    created = client.call([["x:Directory/set", {"create": {"new": directory}}, "c0"]])
    created_map = _argument(created).get("created")
    if not isinstance(created_map, dict):
        raise RuntimeError(f"directory creation failed: {created!r}")
    entry = created_map.get("new")
    if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
        raise RuntimeError(f"directory creation returned no id: {entry!r}")
    return str(entry["id"])


def set_default_directory(client: JmapClient, directory_id: str) -> None:
    client.call(
        [
            [
                "x:Authentication/set",
                authentication_update(directory_id),
                "c0",
            ]
        ]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--user", default="admin")
    parser.add_argument(
        "--password", default=os.environ.get("STALWART_RECOVERY_PASSWORD", "")
    )
    parser.add_argument("--issuer-url", required=True)
    parser.add_argument("--username-domain", required=True)
    parser.add_argument("--audience", default="stalwart-mail")
    parser.add_argument("--description", default="Keycloak")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    directory = directory_object(
        issuer_url=args.issuer_url,
        username_domain=args.username_domain,
        audience=args.audience,
        description=args.description,
    )
    if args.dry_run:
        print(
            json.dumps(
                {
                    "directory": directory,
                    "authentication": authentication_update("<directory-id>"),
                },
                indent=2,
            )
        )
        return 0

    if not args.password:
        print(
            "missing Stalwart admin password (--password or "
            "STALWART_RECOVERY_PASSWORD)",
            file=sys.stderr,
        )
        return 1

    client = JmapClient(url=args.url, user=args.user, password=args.password)
    try:
        directory_id = ensure_directory(
            client, description=args.description, directory=directory
        )
        set_default_directory(client, directory_id)
    except RuntimeError as exc:
        print(f"failed: {exc}", file=sys.stderr)
        return 1

    print(f"directory {directory_id} is now the default authentication directory")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
