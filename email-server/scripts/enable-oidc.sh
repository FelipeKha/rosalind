#!/usr/bin/env bash
# Make Keycloak the Stalwart authentication directory for both mail profiles.
#
# Requires the root Keycloak service to be running and reachable at
# MAIL_OIDC_ISSUER_URL from both this host and the Stalwart containers.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

if [[ ! -f .env ]]; then
	cp .env.example .env
fi
set -a
# shellcheck disable=SC1091
. ./.env
set +a

: "${MAIL_OIDC_ENABLED:=true}"
: "${MAIL_OIDC_ISSUER_URL:=http://host.docker.internal:8080/realms/rosalind}"
: "${MAIL_OIDC_AUDIENCE:=stalwart-mail}"
: "${STALWART_RECOVERY_PASSWORD:=admin-dev-password}"

if [[ "$MAIL_OIDC_ENABLED" != "true" ]]; then
	echo "MAIL_OIDC_ENABLED is not true; skipping OIDC directory setup"
	exit 0
fi

if ! curl -fsS "$MAIL_OIDC_ISSUER_URL/.well-known/openid-configuration" >/dev/null; then
	echo "Keycloak is not reachable at $MAIL_OIDC_ISSUER_URL" >&2
	echo "Start the root stack and run 'just keycloak-bootstrap' first." >&2
	exit 1
fi

echo "Stopping running mail servers..."
docker compose stop mail-alice mail-bob >/dev/null 2>&1 || true

echo "Starting Stalwart recovery instances..."
docker compose --profile recovery up -d --wait \
	mail-alice-recovery mail-bob-recovery

echo "Configuring OIDC directory for Alice..."
python3 scripts/stalwart-oidc.py \
	--url "http://127.0.0.1:${MAIL_ALICE_RECOVERY_HTTP_PORT:-8182}" \
	--user admin \
	--password "$STALWART_RECOVERY_PASSWORD" \
	--issuer-url "$MAIL_OIDC_ISSUER_URL" \
	--username-domain "${ALICE_DOMAIN:-alice.rosalind.test}" \
	--audience "$MAIL_OIDC_AUDIENCE"

echo "Configuring OIDC directory for Bob..."
python3 scripts/stalwart-oidc.py \
	--url "http://127.0.0.1:${MAIL_BOB_RECOVERY_HTTP_PORT:-8183}" \
	--user admin \
	--password "$STALWART_RECOVERY_PASSWORD" \
	--issuer-url "$MAIL_OIDC_ISSUER_URL" \
	--username-domain "${BOB_DOMAIN:-bob.rosalind.test}" \
	--audience "$MAIL_OIDC_AUDIENCE"

echo "Stopping recovery instances..."
docker compose --profile recovery stop mail-alice-recovery mail-bob-recovery >/dev/null

echo "Starting mail servers..."
docker compose up -d mail-alice mail-bob
mkdir -p .state
date -u +"%Y-%m-%dT%H:%M:%SZ" >.state/oidc-enabled
echo "OIDC directory enabled for Alice and Bob."
