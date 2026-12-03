#!/usr/bin/env python3
"""Enable browser-facing JMAP for Bulwark on one Stalwart instance.

Sets permissive CORS and reads the browser address from ``X-Forwarded-For`` so
Bulwark's sign-in checks are rate limited per browser instead of per container.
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

HTTP_UPDATE = {
    "update": {
        "singleton": {
            "usePermissiveCors": True,
            "clientIpSource": "xForwardedFor",
            "forwardedHops": 1,
        }
    }
}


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
        for response in responses:
            if isinstance(response, list) and response and response[0] == "error":
                raise RuntimeError(f"JMAP error: {response[1]}")
        return responses


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--user", default="admin")
    parser.add_argument(
        "--password", default=os.environ.get("STALWART_RECOVERY_PASSWORD", "")
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    calls: list[list[object]] = [
        ["x:Http/set", HTTP_UPDATE, "c0"],
        ["x:Action/set", {"create": {"r": {"@type": "ReloadSettings"}}}, "c1"],
    ]
    if args.dry_run:
        print(json.dumps({"methodCalls": calls, "using": _USING}, indent=2))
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
        client.call(calls)
    except RuntimeError as exc:
        print(f"failed: {exc}", file=sys.stderr)
        return 1

    print("browser JMAP CORS enabled")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
