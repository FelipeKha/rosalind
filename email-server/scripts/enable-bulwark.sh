#!/usr/bin/env bash
# Enable browser-facing JMAP (CORS + client IP) for Bulwark on both profiles.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

if [[ ! -f .env ]]; then
	cp .env.example .env
fi
set -a
# shellcheck disable=SC1091
. ./.env
set +a

: "${STALWART_RECOVERY_PASSWORD:=admin-dev-password}"

echo "Stopping running mail servers..."
docker compose stop mail-alice mail-bob >/dev/null 2>&1 || true

echo "Starting Stalwart recovery instances..."
docker compose --profile recovery up -d --wait \
	mail-alice-recovery mail-bob-recovery

for profile in alice bob; do
	if [[ "$profile" == "alice" ]]; then
		prefix="ALICE"
		default_port="8182"
	else
		prefix="BOB"
		default_port="8183"
	fi
	port_var="MAIL_${prefix}_RECOVERY_HTTP_PORT"
	port="${!port_var:-$default_port}"

	echo "Enabling browser JMAP for ${profile}..."
	python3 scripts/enable-bulwark.py \
		--url "http://127.0.0.1:${port}" \
		--user admin \
		--password "$STALWART_RECOVERY_PASSWORD"
done

echo "Stopping recovery instances..."
docker compose --profile recovery stop mail-alice-recovery mail-bob-recovery >/dev/null

echo "Starting mail servers..."
docker compose up -d mail-alice mail-bob
mkdir -p .state
date -u +"%Y-%m-%dT%H:%M:%SZ" >.state/bulwark-cors
echo "Browser JMAP CORS enabled for Alice and Bob."
