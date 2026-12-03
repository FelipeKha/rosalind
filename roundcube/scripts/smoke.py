#!/usr/bin/env python3
"""Verify that Roundcube routes each local profile to its Stalwart instance."""

from __future__ import annotations

import http.cookiejar
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"

DEFAULTS = {
    "ROUNDCUBE_URL": "http://127.0.0.1:8081",
    "ROUNDCUBE_BOB_URL": "http://127.0.0.1:8082",
    "ROUNDCUBE_OAUTH_ENABLED": "true",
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


def login(
    base_url: str, email: str, password: str
) -> urllib.request.OpenerDirector:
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

    return opener


def send_via_roundcube(
    opener: urllib.request.OpenerDirector,
    base_url: str,
    recipient: str,
    subject: str,
) -> None:
    html = (
        opener.open(f"{base_url}/?_task=mail&_action=compose", timeout=15)
        .read()
        .decode()
    )

    compose_id = re.search(r'name="_id" value="([^"]+)"', html)
    token = re.search(r'name="_token" value="([^"]+)"', html)
    sender = re.search(
        r'<select name="_from".*?<option value="([^"]+)"', html, re.S
    )
    if not compose_id or not token or not sender:
        raise RuntimeError("could not read the Roundcube compose form")

    payload = urllib.parse.urlencode(
        {
            "_token": token.group(1),
            "_task": "mail",
            "_action": "send",
            "_id": compose_id.group(1),
            "_attachments": "",
            "_from": sender.group(1),
            "_to": recipient,
            "_subject": subject,
            "_message": "Roundcube smoke test message.",
            "_is_html": "0",
            "_framed": "1",
            "_draft_saveid": "",
            "_draft": "",
            "_unlock": "loading",
            "_lang": "en",
        }
    ).encode()

    response = opener.open(
        f"{base_url}/?_task=mail&_action=send", payload, timeout=30
    )
    body = response.read().decode()
    if "Message sent successfully" not in body:
        raise RuntimeError(
            f"Roundcube did not confirm sending to {recipient}"
        )


def oauth_redirect(url: str) -> None:
    response = urllib.request.urlopen(url, timeout=15)
    final = response.geturl()
    if "/realms/rosalind/protocol/openid-connect/auth" not in final:
        raise RuntimeError(f"Roundcube did not redirect to Keycloak: {final}")
    if "client_id=roundcube-webmail" not in final:
        raise RuntimeError(f"Roundcube used the wrong OAuth client: {final}")


def main() -> int:
    env = load_env()
    base_url = env["ROUNDCUBE_URL"].rstrip("/")

    if env.get("ROUNDCUBE_OAUTH_ENABLED") == "true":
        print("Checking OAuth redirects for both profiles...")
        oauth_redirect(base_url)
        oauth_redirect(env["ROUNDCUBE_BOB_URL"].rstrip("/"))
        print("Roundcube OAuth smoke test passed.")
        return 0

    print(f"Logging in as {env['ALICE_EMAIL']}...")
    alice = login(base_url, env["ALICE_EMAIL"], env["ALICE_PASSWORD"])

    print(f"Logging in as {env['BOB_EMAIL']}...")
    bob = login(base_url, env["BOB_EMAIL"], env["BOB_PASSWORD"])

    stamp = int(time.time())
    print(f"Sending as Bob to {env['ALICE_EMAIL']}...")
    send_via_roundcube(
        bob,
        base_url,
        env["ALICE_EMAIL"],
        f"rosalind-roundcube-bob-{stamp}",
    )

    print(f"Sending as Alice to {env['BOB_EMAIL']}...")
    send_via_roundcube(
        alice,
        base_url,
        env["BOB_EMAIL"],
        f"rosalind-roundcube-alice-{stamp}",
    )

    print("Roundcube smoke test passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Roundcube smoke test failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
