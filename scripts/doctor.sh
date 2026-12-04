#!/usr/bin/env bash
# Diagnose the local mail stack: Keycloak host, gateway, and Bulwark.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

HOST="${ROSALIND_BROWSER_HOST:-auth.rosalind.test}"
ISSUER="http://${HOST}:8080/realms/rosalind"
GATEWAY_URL="${ROSALIND_JMAP_PUBLIC_URL:-http://localhost:8088}"
BULWARK_URL="${BULWARK_URL:-http://localhost:8081}"
failed=0

ok() { printf 'OK   %s\n' "$1"; }
err() {
	printf 'FAIL %s\n' "$1" >&2
	failed=1
}

if discovered=$(curl -fsS --max-time 3 \
	"${ISSUER}/.well-known/openid-configuration" 2>/dev/null); then
	ok "Keycloak reachable at ${ISSUER}"
	issuer=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("issuer", ""))' <<<"$discovered")
	if [[ "$issuer" == "$ISSUER" ]]; then
		ok "issuer is ${ISSUER}"
	else
		err "issuer mismatch: ${issuer:-<missing>}"
	fi
else
	err "Keycloak is not reachable at ${ISSUER} from the host"
	printf '     Add this line to /etc/hosts (requires sudo), then restart the browser:\n' >&2
	printf '       127.0.0.1 %s\n' "$HOST" >&2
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
	if [[ "$authorize" == "${ISSUER}/protocol/openid-connect/auth" ]]; then
		ok "Bulwark authorize endpoint uses ${HOST}"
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

if [[ "$failed" -ne 0 ]]; then
	printf '\nLocal stack doctor found problems.\n' >&2
	exit 1
fi
printf '\nLocal stack doctor passed.\n'
