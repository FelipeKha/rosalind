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

./scripts/generate-dev-certs.sh

if [[ ! -f .state/provisioned ]]; then
	echo "First run: provisioning Stalwart accounts..."
	./scripts/provision.sh
else
	if [[ "${MAIL_OIDC_ENABLED:-true}" == "true" && ! -f .state/oidc-enabled ]]; then
		echo "Enabling Keycloak OIDC for existing mail data..."
		./scripts/enable-oidc.sh
	fi
	if [[ ! -f .state/bulwark-cors ]]; then
		echo "Enabling browser JMAP CORS for Bulwark..."
		./scripts/enable-bulwark.sh
	fi
fi

echo "Starting mail servers..."
docker compose up -d mail-alice mail-bob
docker compose ps
