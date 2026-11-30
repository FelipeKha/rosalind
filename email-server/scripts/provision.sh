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

echo "Stopping recovery instances..."
docker compose --profile recovery stop mail-alice-recovery mail-bob-recovery

mkdir -p .state
date -u +"%Y-%m-%dT%H:%M:%SZ" >.state/provisioned

echo "Starting mail servers..."
docker compose up -d mail-alice mail-bob
echo "Provisioning complete."
