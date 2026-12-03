#!/usr/bin/env python3
"""Prove Stalwart accepts Keycloak tokens over IMAP and SMTP XOAUTH2.

Obtains a user access token through the dev-only ``rosalind-mail-test`` public
client, then authenticates to IMAP and SMTP over STARTTLS. This tests the
Stalwart side of mail SSO independently of the webmail client.
"""

from __future__ import annotations

import argparse
import base64
import imaplib
import json
import os
import smtplib
import ssl
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROOT_ENV = ROOT.parent / ".env"
MAIL_ENV = ROOT / ".env"


def load_env() -> dict[str, str]:
    env = dict(os.environ)
    for path in (ROOT_ENV, MAIL_ENV):
        if not path.exists():
            continue
        for raw_line in path.read_text().splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env.setdefault(key.strip(), value.strip().strip("\"'"))
    return env


def get_token(
    *,
    issuer: str,
    client_id: str,
    username: str,
    password: str,
) -> str:
    url = f"{issuer.rstrip('/')}/protocol/openid-connect/token"
    payload = urllib.parse.urlencode(
        {
            "grant_type": "password",
            "client_id": client_id,
            "username": username,
            "password": password,
            "scope": "openid email profile urn:ietf:params:oauth:scope:mail",
        }
    ).encode()
    request = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.load(response)
    except (urllib.error.URLError, ValueError) as exc:
        raise RuntimeError(f"token request failed: {exc}") from exc
    token = body.get("access_token")
    if not isinstance(token, str) or not token:
        raise RuntimeError("token response did not contain an access token")
    return token


def xoauth2_string(username: str, token: str) -> str:
    return f"user={username}\x01auth=Bearer {token}\x01\x01"


def imap_check(*, host: str, port: int, username: str, token: str) -> None:
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    client = imaplib.IMAP4(host, port)
    try:
        client.starttls(ssl_context=context)
        mechanisms = client.capability()[1]
        capability_text = " ".join(
            item.decode() if isinstance(item, bytes) else str(item)
            for item in mechanisms
        )
        if "AUTH=XOAUTH2" not in capability_text.upper():
            raise RuntimeError("IMAP did not advertise AUTH=XOAUTH2 after STARTTLS")
        auth_string = xoauth2_string(username, token)
        client.authenticate("XOAUTH2", lambda _: auth_string.encode())
        status, _ = client.select("INBOX", readonly=True)
        if status != "OK":
            raise RuntimeError("IMAP could not select INBOX after XOAUTH2")
    finally:
        try:
            client.logout()
        except Exception:
            pass


def smtp_check(*, host: str, port: int, username: str, token: str) -> None:
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    client = smtplib.SMTP(host, port, timeout=20)
    try:
        client.ehlo()
        client.starttls(context=context)
        client.ehlo()
        mechanisms = client.esmtp_features.get("auth", "")
        if "XOAUTH2" not in mechanisms.upper():
            raise RuntimeError("SMTP did not advertise XOAUTH2 after STARTTLS")
        auth_string = xoauth2_string(username, token)
        client.auth(
            "XOAUTH2", lambda _=None: auth_string.encode(), initial_response_ok=True
        )
    finally:
        try:
            client.quit()
        except Exception:
            pass


def main(argv: list[str] | None = None) -> int:
    env = load_env()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--issuer",
        default=env.get(
            "MAIL_OIDC_ISSUER_URL",
            "http://host.docker.internal:8080/realms/rosalind",
        ),
    )
    parser.add_argument("--client-id", default="rosalind-mail-test")
    parser.add_argument("--email", default="alice@alice.rosalind.test")
    parser.add_argument(
        "--password",
        default=env.get("ALICE_KEYCLOAK_PASSWORD", "alice-keycloak-password"),
    )
    parser.add_argument("--imap-host", default="127.0.0.1")
    parser.add_argument(
        "--imap-port", type=int, default=int(env.get("MAIL_ALICE_IMAP_PORT", "1143"))
    )
    parser.add_argument("--smtp-host", default="127.0.0.1")
    parser.add_argument(
        "--smtp-port",
        type=int,
        default=int(env.get("MAIL_ALICE_SUBMISSION_PORT", "1587")),
    )
    args = parser.parse_args(argv)

    try:
        token = get_token(
            issuer=args.issuer,
            client_id=args.client_id,
            username=args.email,
            password=args.password,
        )
        print("obtained access token")
        imap_check(
            host=args.imap_host,
            port=args.imap_port,
            username=args.email,
            token=token,
        )
        print("IMAP XOAUTH2 authentication succeeded")
        smtp_check(
            host=args.smtp_host,
            port=args.smtp_port,
            username=args.email,
            token=token,
        )
        print("SMTP XOAUTH2 authentication succeeded")
    except Exception as exc:
        print(f"OAuth mail smoke test failed: {exc}", file=sys.stderr)
        return 1

    print("OAuth mail smoke test passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
