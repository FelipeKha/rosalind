#!/usr/bin/env python3
"""End-to-end smoke test for the local Stalwart setup.

Runs on the host and uses the loopback ports published by compose.yaml.
Sends mail within one profile and across the two profiles, then checks IMAP.
"""

from __future__ import annotations

import imaplib
import os
import smtplib
import sys
import time
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"

DEFAULTS = {
    "ALICE_DOMAIN": "alice.rosalind.test",
    "ALICE_USER": "alice",
    "ALICE_PASSWORD": "alice-dev-password",
    "MAIL_ALICE_IMAP_PORT": "1143",
    "MAIL_ALICE_SUBMISSION_PORT": "1587",
    "BOB_DOMAIN": "bob.rosalind.test",
    "BOB_USER": "bob",
    "BOB_PASSWORD": "bob-dev-password",
    "MAIL_BOB_IMAP_PORT": "2143",
    "MAIL_BOB_SUBMISSION_PORT": "2587",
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


def send(host: str, port: int, user: str, password: str, to: str, subject: str) -> None:
    message = EmailMessage()
    message["From"] = user
    message["To"] = to
    message["Subject"] = subject
    message.set_content(f"Local smoke test message: {subject}\n")

    with smtplib.SMTP(host, port, timeout=15) as smtp:
        smtp.ehlo()
        smtp.login(user, password)
        smtp.send_message(message)


def wait_for_subject(
    host: str,
    port: int,
    user: str,
    password: str,
    subject: str,
    timeout: float = 30.0,
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        imap = imaplib.IMAP4(host, port, timeout=15)
        try:
            imap.login(user, password)
            status, _ = imap.select("INBOX")
            if status != "OK":
                raise RuntimeError(f"could not select INBOX for {user}")
            status, data = imap.search(None, f'SUBJECT "{subject}"')
            if status == "OK" and data and data[0].split():
                return
        finally:
            try:
                imap.logout()
            except Exception:
                pass
        time.sleep(1)
    raise TimeoutError(f"message with subject {subject!r} not found for {user}")


def main() -> int:
    env = load_env()

    alice = f"{env['ALICE_USER']}@{env['ALICE_DOMAIN']}"
    bob = f"{env['BOB_USER']}@{env['BOB_DOMAIN']}"

    alice_imap = int(env["MAIL_ALICE_IMAP_PORT"])
    alice_smtp = int(env["MAIL_ALICE_SUBMISSION_PORT"])
    bob_imap = int(env["MAIL_BOB_IMAP_PORT"])
    bob_smtp = int(env["MAIL_BOB_SUBMISSION_PORT"])

    stamp = int(time.time())
    self_subject = f"rosalind-smoke-self-{stamp}"
    cross_subject = f"rosalind-smoke-cross-{stamp}"

    print(f"Sending self message for {alice}...")
    send("127.0.0.1", alice_smtp, alice, env["ALICE_PASSWORD"], alice, self_subject)
    wait_for_subject("127.0.0.1", alice_imap, alice, env["ALICE_PASSWORD"], self_subject)

    print(f"Sending cross-profile message {alice} -> {bob}...")
    send("127.0.0.1", alice_smtp, alice, env["ALICE_PASSWORD"], bob, cross_subject)
    wait_for_subject("127.0.0.1", bob_imap, bob, env["BOB_PASSWORD"], cross_subject)

    print("Sending cross-profile message Bob -> Alice...")
    reply_subject = f"rosalind-smoke-reply-{stamp}"
    send("127.0.0.1", bob_smtp, bob, env["BOB_PASSWORD"], alice, reply_subject)
    wait_for_subject("127.0.0.1", alice_imap, alice, env["ALICE_PASSWORD"], reply_subject)

    print("Smoke test passed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Smoke test failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
