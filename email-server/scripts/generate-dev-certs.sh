#!/usr/bin/env bash
# Generate the local development TLS certificate used by Stalwart IMAP/SMTP.
# XOAUTH2 is only accepted over TLS, so this is required for Keycloak mail auth.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
mkdir -p certs

if [[ -f certs/fullchain.pem && -f certs/privkey.pem ]]; then
	echo "TLS certificate already exists in email-server/certs"
	exit 0
fi

openssl req -x509 -newkey rsa:2048 -nodes -days 3650 \
	-keyout certs/privkey.pem \
	-out certs/fullchain.pem \
	-subj "/CN=mail-alice" \
	-addext "subjectAltName=DNS:mail-alice,DNS:mail-bob,DNS:alice.rosalind.test,DNS:bob.rosalind.test,DNS:localhost"

chmod 600 certs/privkey.pem
echo "Generated dev TLS certificate in email-server/certs"
