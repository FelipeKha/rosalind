#!/usr/bin/env bash
# Configure Keycloak clients and write the Bulwark OAuth/session secrets.
#
# Requires the root docker-compose Keycloak service to be running. Secrets are
# written to bulwark/.env (mode 600) and are never printed or committed.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../.."

if [[ -f .env ]]; then
	set -a
	# shellcheck disable=SC1091
	. ./.env
	set +a
fi

if [[ -f bulwark/.env ]]; then
	set -a
	# shellcheck disable=SC1091
	. ./bulwark/.env
	set +a
fi

: "${KEYCLOAK_ADMIN_USER:=admin}"
: "${KEYCLOAK_ADMIN_PASSWORD:=admin}"
: "${KEYCLOAK_KCADM_SERVER:=http://localhost:8080}"

kcadm() {
	docker compose exec -T keycloak /opt/keycloak/bin/kcadm.sh "$@"
}

kcadm config credentials \
	--server "$KEYCLOAK_KCADM_SERVER" \
	--realm master \
	--user "$KEYCLOAK_ADMIN_USER" \
	--password "$KEYCLOAK_ADMIN_PASSWORD" >/dev/null

# Apply the local-part signup user profile and the custom login theme.
keycloak_http="${KEYCLOAK_KCADM_SERVER}"
admin_token=$(curl -fsS -X POST "$keycloak_http/realms/master/protocol/openid-connect/token" \
	-d client_id=admin-cli \
	-d username="$KEYCLOAK_ADMIN_USER" \
	-d password="$KEYCLOAK_ADMIN_PASSWORD" \
	-d grant_type=password |
	python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
curl -fsS -o /dev/null -X PUT \
	-H "Authorization: Bearer $admin_token" \
	-H "Content-Type: application/json" \
	--data @keycloak/user-profile.json \
	"$keycloak_http/admin/realms/rosalind/users/profile"
kcadm update realms/rosalind -s loginTheme=rosalind >/dev/null
kcadm update realms/rosalind -s sslRequired=none >/dev/null
kcadm update events/config -r rosalind -s eventsEnabled=true >/dev/null
echo "Keycloak user profile, login theme, dev SSL and event logging applied"

secret="${BULWARK_OAUTH_CLIENT_SECRET:-}"
if [[ -z "$secret" ]]; then
	secret=$(openssl rand -hex 32)
fi

client_json=$(kcadm get clients -r rosalind -q clientId=bulwark-webmail --fields id 2>/dev/null || true)
if [[ "$client_json" != *'"id"'* ]]; then
	kcadm create clients -r rosalind \
		-s clientId=bulwark-webmail \
		-s "name=Bulwark Webmail" \
		-s enabled=true \
		-s publicClient=false \
		-s standardFlowEnabled=true \
		-s directAccessGrantsEnabled=false \
		-s serviceAccountsEnabled=false \
		-s 'attributes={"pkce.code.challenge.method":"S256"}' \
		-s 'redirectUris=["http://localhost:8081/*","http://127.0.0.1:8081/*"]' \
		-s 'webOrigins=["http://localhost:8081","http://127.0.0.1:8081"]' \
		-s 'defaultClientScopes=["basic","web-origins","acr","profile","email","stalwart-mail-audience","urn:ietf:params:oauth:scope:mail","mail:read","mail:send"]' >/dev/null
	client_json=$(kcadm get clients -r rosalind -q clientId=bulwark-webmail --fields id)
fi
client_id=$(printf '%s' "$client_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["id"])')

kcadm update "clients/$client_id" -r rosalind \
	-s "secret=$secret" \
	-s publicClient=false \
	-s standardFlowEnabled=true \
	-s directAccessGrantsEnabled=false \
	-s serviceAccountsEnabled=false \
	-s 'attributes={"pkce.code.challenge.method":"S256"}' \
	-s 'redirectUris=["http://localhost:8081/*","http://127.0.0.1:8081/*"]' \
	-s 'webOrigins=["http://localhost:8081","http://127.0.0.1:8081"]' \
	-s 'defaultClientScopes=["basic","web-origins","acr","profile","email","stalwart-mail-audience","urn:ietf:params:oauth:scope:mail","mail:read","mail:send"]' >/dev/null

mail_test_json=$(kcadm get clients -r rosalind -q clientId=rosalind-mail-test --fields id 2>/dev/null || true)
if [[ "$mail_test_json" == *'"id"'* ]]; then
	mail_test_id=$(printf '%s' "$mail_test_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["id"])')
	kcadm update "clients/$mail_test_id" -r rosalind \
		-s publicClient=true \
		-s standardFlowEnabled=false \
		-s directAccessGrantsEnabled=true >/dev/null
else
	kcadm create clients -r rosalind \
		-s clientId=rosalind-mail-test \
		-s enabled=true \
		-s publicClient=true \
		-s standardFlowEnabled=false \
		-s directAccessGrantsEnabled=true \
		-s 'defaultClientScopes=["basic","profile","email","stalwart-mail-audience","urn:ietf:params:oauth:scope:mail"]' >/dev/null
fi

session_secret="${BULWARK_SESSION_SECRET:-}"
if [[ -z "$session_secret" ]]; then
	session_secret=$(openssl rand -base64 32)
fi

admin_password="${BULWARK_ADMIN_PASSWORD:-}"
if [[ -z "$admin_password" ]]; then
	admin_password=$(openssl rand -hex 16)
fi

bulwark_env="bulwark/.env"
if [[ ! -f "$bulwark_env" ]]; then
	cp bulwark/.env.example "$bulwark_env"
fi
python3 - "$bulwark_env" "$secret" "$session_secret" "$admin_password" <<'PY'
import sys
from pathlib import Path

path = Path(sys.argv[1])
updates = {
    "OAUTH_CLIENT_SECRET": sys.argv[2],
    "SESSION_SECRET": sys.argv[3],
    "ADMIN_PASSWORD": sys.argv[4],
}
lines = path.read_text().splitlines()
seen: set[str] = set()
output: list[str] = []
for line in lines:
    key = line.split("=", 1)[0].strip()
    if key in updates:
        output.append(f"{key}={updates[key]}")
        seen.add(key)
    else:
        output.append(line)
for key, value in updates.items():
    if key not in seen:
        output.append(f"{key}={value}")
path.write_text("\n".join(output) + "\n")
PY
chmod 600 "$bulwark_env"
echo "Bulwark OAuth/session secrets written to $bulwark_env"
