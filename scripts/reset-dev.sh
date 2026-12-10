#!/usr/bin/env bash
# DESTRUCTIVE dev reset: purges mail environments, control identities, Keycloak
# users and Bulwark sessions. It never touches the Rosalind Postgres/SeaweedFS
# raw-data volumes.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

if [[ "${FORCE:-0}" != "1" ]]; then
	printf 'This deletes all dev mail environments, control identities, Keycloak users,\n'
	printf 'and Bulwark sessions. Rosalind Postgres/SeaweedFS raw data is NOT deleted.\n'
	read -r -p "Type 'reset' to continue: " answer
	[[ "$answer" == "reset" ]] || {
		echo "Cancelled."
		exit 1
	}
fi

command -v docker >/dev/null || {
	echo "docker is required" >&2
	exit 1
}

echo "Building control-plane worker..."
docker compose build control-plane-worker >/dev/null

echo "Starting mail/control infrastructure..."
docker compose up -d postgres mail-postgres mail-seaweedfs \
	temporal-postgres temporal control-plane-migrate control-plane-worker >/dev/null

WORKER_CONTAINER=$(docker compose ps -q control-plane-worker)
for _ in $(seq 1 30); do
	running=$(docker inspect --format '{{.State.Running}}' "$WORKER_CONTAINER" 2>/dev/null || echo false)
	[[ "$running" == "true" ]] && break
	sleep 1
done
[[ "$running" == "true" ]] || {
	echo "control-plane worker did not start" >&2
	exit 1
}

echo "Purging existing mail environments..."
docker compose exec -T control-plane-worker python - <<'PY'
from sqlalchemy import create_engine, text

from rosalind_control_plane.composition import build_mail_provisioning_service
from rosalind_control_plane.config import settings

engine = create_engine(settings.control_database_url)
with engine.connect() as connection:
    ids = [
        row[0]
        for row in connection.execute(
            text(
                "SELECT environment_id FROM control.mail_environments "
                "WHERE status <> 'deleted'"
            )
        )
    ]
service = build_mail_provisioning_service()
for environment_id in ids:
    try:
        service.delete(environment_id, purge_data=True)
        print(f"purged {environment_id}")
    except Exception as exc:  # noqa: BLE001 - best-effort dev reset
        print(f"cleanup failed for {environment_id}: {type(exc).__name__}")
engine.dispose()
PY

echo "Truncating control mail/identity tables..."
docker compose exec -T postgres psql -U rosalind -d rosalind_control \
	-v ON_ERROR_STOP=1 \
	-c "TRUNCATE control.mail_environments, control.principals, control.accounts CASCADE;"

VOLUME=$(docker volume ls -q | grep -E '_keycloak_db_data$' | head -1 || true)
if [[ -n "$VOLUME" && "$VOLUME" != *keycloak_db_data* ]]; then
	echo "refusing to remove unexpected volume: ${VOLUME}" >&2
	exit 1
fi

if [[ -n "$VOLUME" ]]; then
	echo "Resetting Keycloak (volume ${VOLUME} only)..."
	docker compose stop keycloak keycloak-db >/dev/null 2>&1 || true
	docker volume rm "$VOLUME" >/dev/null
else
	echo "No existing Keycloak database volume; starting fresh."
fi
docker compose up -d keycloak >/dev/null

KEYCLOAK_CONTAINER=$(docker compose ps -q keycloak)
for _ in $(seq 1 60); do
	health=$(docker inspect --format '{{.State.Health.Status}}' "$KEYCLOAK_CONTAINER" 2>/dev/null || echo starting)
	[[ "$health" == "healthy" ]] && break
	sleep 2
done
[[ "$health" == "healthy" ]] || {
	echo "Keycloak did not become healthy" >&2
	exit 1
}

echo "Applying Keycloak clients, profile, theme and dev settings..."
./keycloak/scripts/bootstrap-dev.sh >/dev/null

echo "Draining SMTP edge queues..."
for service in postfix-ingress postfix-egress; do
	docker compose exec -T "$service" postsuper -d ALL >/dev/null 2>&1 || true
done

echo "Clearing local mail config/secrets..."
docker compose exec -T control-plane-worker sh -lc '
	if [ -n "${ROSALIND_DB_MAIL_CONFIG_ROOT:-}" ]; then
		rm -rf "$ROSALIND_DB_MAIL_CONFIG_ROOT"/*
	fi
	if [ -n "${ROSALIND_DB_SECRET_ROOT:-}" ]; then
		rm -rf "$ROSALIND_DB_SECRET_ROOT"/mail/*
	fi
'

echo "Clearing Bulwark sessions/settings (mail data is unaffected)..."
BULWARK_CONTAINER=$(docker compose ps -aq bulwark)
BULWARK_VOLUME=""
if [[ -n "$BULWARK_CONTAINER" ]]; then
	BULWARK_VOLUME=$(docker inspect "$BULWARK_CONTAINER" --format '{{range .Mounts}}{{if eq .Destination "/app/data"}}{{.Name}}{{end}}{{end}}')
else
	BULWARK_VOLUME=$(docker volume ls -q | grep -E '_bulwark_data$' | head -1 || true)
fi
if [[ -n "$BULWARK_VOLUME" && "$BULWARK_VOLUME" == *bulwark_data* ]]; then
	docker compose rm -sf bulwark >/dev/null 2>&1 || true
	docker volume rm "$BULWARK_VOLUME" >/dev/null || true
fi

if [[ -f infra/caddy/certs/rootCA.pem ]]; then
	mkdir -p "$HOME/.rosalind/ca"
	cp infra/caddy/certs/rootCA.pem "$HOME/.rosalind/ca/rootCA.pem"
fi

echo "Dev reset complete. Recreate services with:"
echo "  docker compose up -d --build control-plane-worker control-plane-api jmap-gateway bulwark caddy"
echo "Then add this line to /etc/hosts if you have not already:"
echo "  127.0.0.1 rosalind.test app.rosalind.test auth.rosalind.test mail.rosalind.test jmap.rosalind.test mcp.rosalind.test"
echo "Trust the mkcert local CA if needed: mkcert -install"
