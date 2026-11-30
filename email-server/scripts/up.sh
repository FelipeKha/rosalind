#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

docker network inspect rosalind-mail >/dev/null 2>&1 ||
	docker network create rosalind-mail

if [[ ! -f .state/provisioned ]]; then
	echo "First run: provisioning Stalwart accounts..."
	./scripts/provision.sh
fi

echo "Starting mail servers..."
docker compose up -d mail-alice mail-bob
docker compose ps
