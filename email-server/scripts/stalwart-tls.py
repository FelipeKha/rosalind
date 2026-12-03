#!/usr/bin/env python3
"""Register the dev TLS certificate with a Stalwart instance.

Stalwart reads certificate and key files from inside the container. This
script references the mounted paths, so the same paths must exist at
``--cert``/``--key`` in the target container.

Use ``--dry-run`` to print the JMAP payload.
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


def _argument(responses: list[object]) -> dict[str, object]:
    first = responses[0]
    if not isinstance(first, list) or len(first) < 2 or not isinstance(first[1], dict):
        raise RuntimeError("unexpected JMAP method response")
    return first[1]


def certificate_object(*, cert: str, key: str) -> dict[str, object]:
    return {
        "certificate": {"@type": "File", "filePath": cert},
        "privateKey": {"@type": "File", "filePath": key},
    }


def ensure_certificate(
    client: JmapClient, *, certificate: dict[str, object], required_sans: set[str]
) -> bool:
    existing = _argument(client.call([["x:Certificate/get", {"ids": None}, "c0"]]))
    entries = existing.get("list")
    if isinstance(entries, list):
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            sans = entry.get("subjectAlternativeNames")
            if isinstance(sans, list) and required_sans.issubset(set(map(str, sans))):
                return False

    created = client.call(
        [["x:Certificate/set", {"create": {"new": certificate}}, "c0"]]
    )
    created_map = _argument(created).get("created")
    if not isinstance(created_map, dict) or "new" not in created_map:
        raise RuntimeError(f"certificate creation failed: {created!r}")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8182")
    parser.add_argument("--user", default="admin")
    parser.add_argument(
        "--password", default=os.environ.get("STALWART_RECOVERY_PASSWORD", "")
    )
    parser.add_argument("--cert", default="/etc/stalwart/tls/fullchain.pem")
    parser.add_argument("--key", default="/etc/stalwart/tls/privkey.pem")
    parser.add_argument(
        "--sans",
        default="mail-alice,mail-bob,alice.rosalind.test,bob.rosalind.test,localhost",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    certificate = certificate_object(cert=args.cert, key=args.key)
    required_sans = {item.strip() for item in args.sans.split(",") if item.strip()}

    if args.dry_run:
        print(json.dumps({"certificate": certificate, "sans": sorted(required_sans)}, indent=2))
        return 0

    if not args.password:
        print("missing Stalwart admin password", file=sys.stderr)
        return 1

    client = JmapClient(url=args.url, user=args.user, password=args.password)
    try:
        created = ensure_certificate(
            client, certificate=certificate, required_sans=required_sans
        )
    except RuntimeError as exc:
        print(f"failed: {exc}", file=sys.stderr)
        return 1

    print("certificate registered" if created else "certificate already present")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
