#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

if [[ ! -f .env ]]; then
	cp .env.example .env
	echo "Created email-server/.env from .env.example"
fi

set -a
# shellcheck disable=SC1091
. ./.env
set +a

docker network inspect rosalind-mail >/dev/null 2>&1 ||
	docker network create rosalind-mail

echo "Stopping any running mail servers..."
docker compose stop mail-alice mail-bob >/dev/null 2>&1 || true

./scripts/generate-dev-certs.sh

echo "Rendering Stalwart provisioning plans..."
python3 scripts/render-plans.py

echo "Starting PostgreSQL and SeaweedFS..."
docker compose up -d mail-db mail-s3 mail-s3-init

echo "Starting Stalwart recovery instances..."
docker compose --profile recovery up -d --wait \
	mail-alice-recovery mail-bob-recovery

echo "Provisioning Alice..."
docker compose --profile recovery run --rm provision-alice

echo "Provisioning Bob..."
docker compose --profile recovery run --rm provision-bob

echo "Registering the dev TLS certificate..."
python3 scripts/stalwart-tls.py \
	--url "http://127.0.0.1:${MAIL_ALICE_RECOVERY_HTTP_PORT:-8182}" \
	--user admin \
	--password "$STALWART_RECOVERY_PASSWORD" \
	--cert /etc/stalwart/tls/fullchain.pem \
	--key /etc/stalwart/tls/privkey.pem
python3 scripts/stalwart-tls.py \
	--url "http://127.0.0.1:${MAIL_BOB_RECOVERY_HTTP_PORT:-8183}" \
	--user admin \
	--password "$STALWART_RECOVERY_PASSWORD" \
	--cert /etc/stalwart/tls/fullchain.pem \
	--key /etc/stalwart/tls/privkey.pem

echo "Stopping recovery instances..."
docker compose --profile recovery stop mail-alice-recovery mail-bob-recovery

mkdir -p .state
date -u +"%Y-%m-%dT%H:%M:%SZ" >.state/provisioned
date -u +"%Y-%m-%dT%H:%M:%SZ" >.state/bulwark-cors

echo "Starting mail servers..."
docker compose up -d mail-alice mail-bob

if [[ "${MAIL_PROVISION_INTEGRATION_CREDENTIAL:-true}" == "true" ]]; then
	# Must run while the account password path is still the default; the
	# resulting app password keeps working after OIDC is enabled.
	python3 scripts/provision-integration-credential.py --profile alice ||
		echo "warning: could not provision the source-integration credential" >&2
fi

if [[ "${MAIL_OIDC_ENABLED:-true}" == "true" ]]; then
	./scripts/enable-oidc.sh
fi

echo "Provisioning complete."
