#!/usr/bin/env python3
"""Verify that Roundcube routes each local profile to its Stalwart instance."""

from __future__ import annotations

import http.cookiejar
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"

DEFAULTS = {
    "ROUNDCUBE_URL": "http://127.0.0.1:8081",
    "ALICE_EMAIL": "alice@alice.rosalind.test",
    "ALICE_PASSWORD": "alice-dev-password",
    "BOB_EMAIL": "bob@bob.rosalind.test",
    "BOB_PASSWORD": "bob-dev-password",
}


def load_env() -> dict[str, str]:
    env = dict(os.environ)
    if ENV_FILE.exists():
        for raw_line in ENV_FILE.read_text().splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env.setdefault(key.strip(), value.strip().strip("\"'"))
    for key, value in DEFAULTS.items():
        env.setdefault(key, value)
    return env


def login(base_url: str, email: str, password: str) -> None:
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(jar)
    )

    html = opener.open(f"{base_url}/", timeout=15).read().decode()
    match = re.search(r'name="_token" value="([^"]+)"', html)
    if not match:
        raise RuntimeError("could not find Roundcube login token")

    payload = urllib.parse.urlencode(
        {
            "_token": match.group(1),
            "_task": "login",
            "_action": "login",
            "_timezone": "_default_",
            "_url": "",
            "_user": email,
            "_pass": password,
        }
    ).encode()

    response = opener.open(f"{base_url}/?_task=login", payload, timeout=15)
    body = response.read().decode()
    if "_task=mail" not in response.geturl() or "Inbox" not in body:
        raise RuntimeError(f"login did not reach the inbox for {email}")


def main() -> int:
    env = load_env()
    base_url = env["ROUNDCUBE_URL"].rstrip("/")

    print(f"Logging in as {env['ALICE_EMAIL']}...")
    login(base_url, env["ALICE_EMAIL"], env["ALICE_PASSWORD"])

    print(f"Logging in as {env['BOB_EMAIL']}...")
    login(base_url, env["BOB_EMAIL"], env["BOB_PASSWORD"])

    print("Roundcube smoke test passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Roundcube smoke test failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
