#!/usr/bin/env bash
# Basic SMTP smoke test for the shared edge.
#
#   MAIL_SMOKE_TO=alice@rosalind.test ./scripts/mail-smoke.sh
#
# Sends one message to the local ingress and prints both queues. It does not
# assert delivery; use the recipient's mailbox (JMAP/IMAP) to confirm arrival.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

TO="${MAIL_SMOKE_TO:-}"
FROM="${MAIL_SMOKE_FROM:-postmaster@rosalind.test}"
HOST="${MAIL_SMOKE_HOST:-127.0.0.1}"
PORT="${MAIL_SMOKE_PORT:-25}"

if [[ -z "$TO" ]]; then
	echo "MAIL_SMOKE_TO is required (e.g. MAIL_SMOKE_TO=alice@rosalind.test)" >&2
	exit 1
fi

echo "Checking edge services..."
docker compose ps postfix-ingress postfix-egress postfix-dovecot

echo "Sending test message ${FROM} -> ${TO} via ${HOST}:${PORT}..."
python3 - "$HOST" "$PORT" "$FROM" "$TO" <<'PY'
import smtplib
import sys

host, port, sender, recipient = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
message = (
    f"From: {sender}\r\n"
    f"To: {recipient}\r\n"
    "Subject: Rosalind SMTP smoke test\r\n"
    "MIME-Version: 1.0\r\n"
    "Content-Type: text/plain; charset=utf-8\r\n"
    "\r\n"
    "Hello from the Rosalind SMTP smoke test.\r\n"
)
with smtplib.SMTP(host, port, timeout=10) as smtp:
    smtp.ehlo()
    smtp.sendmail(sender, [recipient], message.encode("utf-8"))
print("accepted by ingress")
PY

echo "Ingress queue:"
docker compose exec -T postfix-ingress mailq || true
echo "Egress queue:"
docker compose exec -T postfix-egress mailq || true
