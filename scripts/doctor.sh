#!/usr/bin/env bash
# Diagnose the local mail/onboarding stack through the rosalind.test HTTPS edge.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

CA="${ROSALIND_DEV_CA:-$HOME/.rosalind/ca/rootCA.pem}"
KEYCLOAK_ISSUER="${ROSALIND_JMAP_ISSUER:-https://auth.rosalind.test/realms/rosalind}"
LANDING_URL="${ROSALIND_LANDING_URL:-https://rosalind.test}"
APP_URL="${ROSALIND_APP_URL:-https://app.rosalind.test}"
BULWARK_URL="${BULWARK_URL:-https://mail.rosalind.test}"
GATEWAY_URL="${ROSALIND_JMAP_PUBLIC_URL:-https://jmap.rosalind.test}"
HOSTS_LINE="127.0.0.1 rosalind.test app.rosalind.test auth.rosalind.test mail.rosalind.test jmap.rosalind.test mcp.rosalind.test"
failed=0

ok() { printf 'OK   %s\n' "$1"; }
err() {
	printf 'FAIL %s\n' "$1" >&2
	failed=1
}

CURL=(/usr/bin/curl --silent --show-error --fail --max-time 5)
if [[ -f "$CA" ]]; then
	CURL+=(--cacert "$CA")
else
	err "local CA bundle not found at ${CA} (run mkcert -install and recreate the certs)"
fi

if discovered=$("${CURL[@]}" --max-time 3 \
	"${KEYCLOAK_ISSUER}/.well-known/openid-configuration" 2>/dev/null); then
	ok "Keycloak reachable at ${KEYCLOAK_ISSUER}"
	issuer=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("issuer", ""))' <<<"$discovered")
	if [[ "$issuer" == "$KEYCLOAK_ISSUER" ]]; then
		ok "issuer is ${KEYCLOAK_ISSUER}"
	else
		err "issuer mismatch: ${issuer:-<missing>}"
	fi
else
	err "Keycloak is not reachable at ${KEYCLOAK_ISSUER} from the host"
fi

metadata=""
for _ in $(seq 1 10); do
	if metadata=$("${CURL[@]}" \
		"${BULWARK_URL}/api/auth/oauth/metadata?server_id=rosalind" 2>/dev/null); then
		break
	fi
	sleep 1
done
if [[ -n "$metadata" ]]; then
	authorize=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("authorization_endpoint", ""))' <<<"$metadata")
	if [[ "$authorize" == "${KEYCLOAK_ISSUER}/protocol/openid-connect/auth" ]]; then
		ok "Bulwark authorize endpoint uses ${KEYCLOAK_ISSUER}"
	else
		err "Bulwark authorize endpoint is ${authorize:-<missing>}"
	fi
else
	err "Bulwark OAuth metadata is not reachable at ${BULWARK_URL}"
fi

if "${CURL[@]}" "${GATEWAY_URL}/healthz" >/dev/null 2>&1; then
	ok "gateway healthy at ${GATEWAY_URL}"
else
	err "gateway is not healthy at ${GATEWAY_URL}"
fi

if "${CURL[@]}" "${BULWARK_URL}/api/health" >/dev/null 2>&1; then
	ok "Bulwark healthy at ${BULWARK_URL}"
else
	err "Bulwark is not healthy at ${BULWARK_URL}"
fi

if portal=$("${CURL[@]}" "${APP_URL}/api/portal/config" 2>/dev/null); then
	client_id=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("client_id", ""))' <<<"$portal")
	if [[ -n "$client_id" ]]; then
		ok "onboarding API reachable at ${APP_URL} (client ${client_id})"
	else
		err "onboarding API returned no client id at ${APP_URL}"
	fi
else
	err "onboarding API is not reachable at ${APP_URL}"
fi

adapter=""
for _ in $(seq 1 5); do
	if adapter=$("${CURL[@]}" "${APP_URL}/keycloak.js" 2>/dev/null); then
		break
	fi
	sleep 1
done
if [[ -n "$adapter" && "$adapter" == *"Keycloak"* && "$adapter" != *"<!DOCTYPE html>"* ]]; then
	ok "onboarding app serves the vendored Keycloak adapter over HTTPS"
else
	err "onboarding app is serving the SPA fallback instead of /keycloak.js"
fi

if "${CURL[@]}" "${LANDING_URL}/" >/dev/null 2>&1; then
	ok "landing page reachable at ${LANDING_URL}"
else
	err "landing page is not reachable at ${LANDING_URL}"
fi

SMTP_HOST="${SMTP_HOST:-127.0.0.1}"
SMTP_PORT="${SMTP_PORT:-25}"
if python3 - "$SMTP_HOST" "$SMTP_PORT" <<'PY'
import socket, sys
host, port = sys.argv[1], int(sys.argv[2])
with socket.create_connection((host, port), timeout=3):
    pass
PY
then
	ok "SMTP ingress reachable at ${SMTP_HOST}:${SMTP_PORT}"
else
	err "SMTP ingress is not reachable at ${SMTP_HOST}:${SMTP_PORT}"
fi

for service in postfix-ingress postfix-egress postfix-dovecot; do
	container=$(docker compose ps -q "$service" 2>/dev/null || true)
	if [[ -n "$container" ]] && [[ "$(docker inspect -f '{{.State.Running}}' "$container" 2>/dev/null)" == "true" ]]; then
		ok "${service} is running"
	else
		err "${service} is not running"
	fi
done

if [[ "$failed" -ne 0 ]]; then
	printf '\nAdd this line to /etc/hosts (requires sudo), then restart the browser:\n' >&2
	printf '   %s\n' "$HOSTS_LINE" >&2
	printf '\nIf TLS fails, trust the mkcert root:\n' >&2
	printf '   mkcert -install\n' >&2
	printf '   %s\n' "$CA" >&2
	printf '\nLocal stack doctor found problems.\n' >&2
	exit 1
fi
printf '\nLocal stack doctor passed.\n'
