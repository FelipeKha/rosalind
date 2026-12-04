#!/usr/bin/env bash
# Diagnose the local mail/onboarding stack through the rosalind.test edge.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

AUTH_HOST="auth.rosalind.test"
KEYCLOAK_ISSUER="${ROSALIND_JMAP_ISSUER:-http://${AUTH_HOST}/realms/rosalind}"
LANDING_URL="${ROSALIND_LANDING_URL:-http://rosalind.test}"
APP_URL="${ROSALIND_APP_URL:-http://app.rosalind.test}"
BULWARK_URL="${BULWARK_URL:-http://mail.rosalind.test}"
GATEWAY_URL="${ROSALIND_JMAP_PUBLIC_URL:-http://jmap.rosalind.test}"
HOSTS_LINE="127.0.0.1 rosalind.test app.rosalind.test auth.rosalind.test mail.rosalind.test jmap.rosalind.test"
failed=0

ok() { printf 'OK   %s\n' "$1"; }
err() {
	printf 'FAIL %s\n' "$1" >&2
	failed=1
}

if discovered=$(curl -fsS --max-time 3 \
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
	if metadata=$(curl -fsS --max-time 5 \
		"${BULWARK_URL}/api/auth/oauth/metadata?server_id=rosalind" 2>/dev/null); then
		break
	fi
	sleep 1
done
if [[ -n "$metadata" ]]; then
	authorize=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("authorization_endpoint", ""))' <<<"$metadata")
	if [[ "$authorize" == "${KEYCLOAK_ISSUER}/protocol/openid-connect/auth" ]]; then
		ok "Bulwark authorize endpoint uses ${AUTH_HOST}"
	else
		err "Bulwark authorize endpoint is ${authorize:-<missing>}"
	fi
else
	err "Bulwark OAuth metadata is not reachable at ${BULWARK_URL}"
fi

if curl -fsS --max-time 5 "${GATEWAY_URL}/healthz" >/dev/null 2>&1; then
	ok "gateway healthy at ${GATEWAY_URL}"
else
	err "gateway is not healthy at ${GATEWAY_URL}"
fi

if curl -fsS --max-time 5 "${BULWARK_URL}/api/health" >/dev/null 2>&1; then
	ok "Bulwark healthy at ${BULWARK_URL}"
else
	err "Bulwark is not healthy at ${BULWARK_URL}"
fi

if portal=$(curl -fsS --max-time 5 "${APP_URL}/api/portal/config" 2>/dev/null); then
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
	if adapter=$(curl -fsS --max-time 5 "${APP_URL}/keycloak.js" 2>/dev/null); then
		break
	fi
	sleep 1
done
if [[ -n "$adapter" && "$adapter" == *"Keycloak"* && "$adapter" != *"<!DOCTYPE html>"* ]]; then
	ok "onboarding app serves the vendored Keycloak adapter"
else
	err "onboarding app is serving the SPA fallback instead of /keycloak.js"
fi

if curl -fsS --max-time 5 "${LANDING_URL}/" >/dev/null 2>&1; then
	ok "landing page reachable at ${LANDING_URL}"
else
	err "landing page is not reachable at ${LANDING_URL}"
fi

if [[ "$failed" -ne 0 ]]; then
	printf '\nAdd this line to /etc/hosts (requires sudo), then restart the browser:\n' >&2
	printf '   %s\n' "$HOSTS_LINE" >&2
	printf '\nLocal stack doctor found problems.\n' >&2
	exit 1
fi
printf '\nLocal stack doctor passed.\n'
