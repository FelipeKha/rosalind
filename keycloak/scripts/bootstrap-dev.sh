#!/usr/bin/env bash
# Configure Keycloak clients and write the Bulwark OAuth/session secrets.
#
# Requires the root docker-compose Keycloak service to be running. Secrets are
# written to bulwark/.env (mode 600) and are never printed or committed.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../.."

# Preserve the existing MCP workload secret across reruns unless the root .env
# explicitly overrides it below.
if [[ -f mcp/.env ]]; then
	set -a
	# shellcheck disable=SC1091
	. ./mcp/.env
	set +a
fi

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

# Rosalind provisions the mailbox address, so it is verified by construction.
# The stock email scope maps the (false) user property; this claim mapper makes
# the token reflect the owned address without inventing a second verification
# flow in Keycloak's registration UI.
ensure_email_verified_mapper() {
	local client_id="$1"
	local config='{"claim.name":"email_verified","claim.value":"true","jsonType.label":"boolean","access.token.claim":"true","id.token.claim":"true","userinfo.token.claim":"true"}'
	local existing mapper_id
	existing=$(kcadm get "clients/$client_id/protocol-mappers/models" -r rosalind \
		--fields id,name 2>/dev/null || true)
	mapper_id=""
	if [[ -n "$existing" ]]; then
		mapper_id=$(printf '%s' "$existing" | python3 -c '
import json, sys
try:
    items = json.load(sys.stdin)
except Exception:
    items = []
for item in items:
    if item.get("name") == "email-verified":
        print(item.get("id", ""))
        break
' 2>/dev/null || true)
	fi
	if [[ -n "$mapper_id" ]]; then
		kcadm update "clients/$client_id/protocol-mappers/models/$mapper_id" -r rosalind \
			-s name=email-verified \
			-s protocol=openid-connect \
			-s protocolMapper=oidc-hardcoded-claim-mapper \
			-s "config=$config" >/dev/null
	else
		kcadm create "clients/$client_id/protocol-mappers/models" -r rosalind \
			-s name=email-verified \
			-s protocol=openid-connect \
			-s protocolMapper=oidc-hardcoded-claim-mapper \
			-s "config=$config" >/dev/null
	fi
}

kcadm config credentials \
	--server "$KEYCLOAK_KCADM_SERVER" \
	--realm master \
	--user "$KEYCLOAK_ADMIN_USER" \
	--password "$KEYCLOAK_ADMIN_PASSWORD" >/dev/null

# Apply the local-part signup user profile and the custom login theme.
keycloak_http="${KEYCLOAK_KCADM_SERVER}"
put_admin() {
	local url="$1"
	shift
	local status
	status=$(curl -sS -o /dev/null -w '%{http_code}' -X PUT -H "Authorization: Bearer $admin_token" "$@" "$url")
	case "$status" in
	200 | 204 | 409) return 0 ;;
	*)
		echo "Keycloak admin PUT failed ($status): $url" >&2
		return 1
		;;
	esac
}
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
		-s 'redirectUris=["http://localhost:8081/*","http://127.0.0.1:8081/*","http://mail.rosalind.test/*","https://mail.rosalind.test/*"]' \
		-s 'webOrigins=["http://localhost:8081","http://127.0.0.1:8081","http://mail.rosalind.test","https://mail.rosalind.test"]' \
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
	-s 'redirectUris=["http://localhost:8081/*","http://127.0.0.1:8081/*","http://mail.rosalind.test/*","https://mail.rosalind.test/*"]' \
	-s 'webOrigins=["http://localhost:8081","http://127.0.0.1:8081","http://mail.rosalind.test","https://mail.rosalind.test"]' \
	-s 'defaultClientScopes=["basic","web-origins","acr","profile","email","stalwart-mail-audience","urn:ietf:params:oauth:scope:mail","mail:read","mail:send"]' >/dev/null
ensure_email_verified_mapper "$client_id"

web_json=$(kcadm get clients -r rosalind -q clientId=rosalind-web --fields id 2>/dev/null || true)
if [[ "$web_json" == *'"id"'* ]]; then
	web_id=$(printf '%s' "$web_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["id"])')
	kcadm update "clients/$web_id" -r rosalind \
		-s publicClient=true \
		-s standardFlowEnabled=true \
		-s directAccessGrantsEnabled=false \
		-s serviceAccountsEnabled=false \
		-s 'attributes={"pkce.code.challenge.method":"S256","post.logout.redirect.uris":"https://app.rosalind.test/*"}' \
		-s 'redirectUris=["http://localhost:3000/*","http://127.0.0.1:3000/*","http://app.rosalind.test/*","https://app.rosalind.test/*"]' \
		-s 'webOrigins=["http://localhost:3000","http://127.0.0.1:3000","http://app.rosalind.test","https://app.rosalind.test"]' \
		-s 'defaultClientScopes=["basic","web-origins","acr","profile","roles","email","rosalind-audience","rosalind-control-audience"]' \
		-s 'optionalClientScopes=["retrieval:search"]' >/dev/null
	ensure_email_verified_mapper "$web_id"
	control_scope_id=$(kcadm get client-scopes -r rosalind \
		--fields id,name 2>/dev/null |
		python3 -c 'import json,sys
try:
    items = json.load(sys.stdin)
except Exception:
    items = []
print(next((item["id"] for item in items if item.get("name") == "rosalind-control-audience"), ""))
' 2>/dev/null || true)
	if [[ -n "$control_scope_id" ]]; then
		curl -fsS -o /dev/null -X PUT \
			-H "Authorization: Bearer $admin_token" \
			"${keycloak_http}/admin/realms/rosalind/clients/${web_id}/default-client-scopes/${control_scope_id}"
	fi
fi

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

# ---------------------------------------------------------------------------
# MCP connector dev secrets (workload client + internal-context signing key)
# ---------------------------------------------------------------------------

scope_id_for_name() {
	local name="$1"
	kcadm get client-scopes -r rosalind --fields id,name 2>/dev/null |
		python3 -c '
import json, sys
name = sys.argv[1]
try:
    items = json.load(sys.stdin)
except Exception:
    items = []
print(next((item.get("id", "") for item in items if item.get("name") == name), ""))
' "$name" 2>/dev/null || true
}

ensure_client_scope() {
	local name="$1"
	local description="$2"
	local consent_screen="${3:-false}"
	local scope_id
	scope_id=$(scope_id_for_name "$name")
	if [[ -z "$scope_id" ]]; then
		kcadm create client-scopes -r rosalind \
			-s "name=$name" \
			-s "description=$description" \
			-s protocol=openid-connect \
			-s "attributes={\"include.in.token.scope\":\"true\",\"display.on.consent.screen\":\"$consent_screen\"}" >/dev/null
		return
	fi
	kcadm update "client-scopes/$scope_id" -r rosalind \
		-s "description=$description" \
		-s "attributes={\"include.in.token.scope\":\"true\",\"display.on.consent.screen\":\"$consent_screen\"}" >/dev/null
}

ensure_audience_client_scope() {
	local name="$1"
	local description="$2"
	local audience="$3"
	local audience_type="${4:-client}"
	ensure_client_scope "$name" "$description" false
	local scope_id mapper_id config
	scope_id=$(scope_id_for_name "$name")
	mapper_id=$(kcadm get "client-scopes/$scope_id/protocol-mappers/models" -r rosalind --fields id,name 2>/dev/null |
		python3 -c '
import json, sys
name = sys.argv[1]
try:
    items = json.load(sys.stdin)
except Exception:
    items = []
print(next((item.get("id", "") for item in items if item.get("name") == name), ""))
' "$name" 2>/dev/null || true)
	if [[ "$audience_type" == "custom" ]]; then
		config="{\"included.custom.audience\":\"$audience\",\"id.token.claim\":\"false\",\"access.token.claim\":\"true\",\"lightweight.claim\":\"false\"}"
	else
		config="{\"included.client.audience\":\"$audience\",\"id.token.claim\":\"false\",\"access.token.claim\":\"true\",\"lightweight.claim\":\"false\"}"
	fi
	if [[ -n "$mapper_id" ]]; then
		kcadm update "client-scopes/$scope_id/protocol-mappers/models/$mapper_id" -r rosalind \
			-s name="$name" \
			-s protocol=openid-connect \
			-s protocolMapper=oidc-audience-mapper \
			-s consentRequired=false \
			-s "config=$config" >/dev/null
	else
		kcadm create "client-scopes/$scope_id/protocol-mappers/models" -r rosalind \
			-s name="$name" \
			-s protocol=openid-connect \
			-s protocolMapper=oidc-audience-mapper \
			-s consentRequired=false \
			-s "config=$config" >/dev/null
	fi
}

mcp_resource_url="${ROSALIND_MCP_RESOURCE_URL:-https://mcp.rosalind.test/}"
cimd_trusted_domains="${ROSALIND_CIMD_TRUSTED_DOMAINS:-localhost,127.0.0.1,claude.ai,vscode.dev,code.visualstudio.com}"
cimd_allow_http_scheme="${ROSALIND_CIMD_ALLOW_HTTP_SCHEME:-false}"
cimd_restrict_same_domain="${ROSALIND_CIMD_RESTRICT_SAME_DOMAIN:-false}"

ensure_client_scope "email:search" "Search email metadata and snippets" true
ensure_client_scope "email:read" "Read the content of an identified email" true
ensure_client_scope "retrieval:internal" "Call the internal retrieval API as a workload" false

retrieval_client_json=$(kcadm get clients -r rosalind -q clientId=rosalind-retrieval --fields id 2>/dev/null || true)
if [[ "$retrieval_client_json" != *'"id"'* ]]; then
	kcadm create clients -r rosalind \
		-s clientId=rosalind-retrieval \
		-s "name=Rosalind Retrieval API" \
		-s enabled=true \
		-s publicClient=false \
		-s bearerOnly=true \
		-s standardFlowEnabled=false \
		-s directAccessGrantsEnabled=false \
		-s serviceAccountsEnabled=false >/dev/null
else
	retrieval_client_id=$(printf '%s' "$retrieval_client_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["id"])')
	kcadm update "clients/$retrieval_client_id" -r rosalind \
		-s "name=Rosalind Retrieval API" \
		-s enabled=true \
		-s publicClient=false \
		-s bearerOnly=true \
		-s standardFlowEnabled=false \
		-s directAccessGrantsEnabled=false \
		-s serviceAccountsEnabled=false >/dev/null
fi

ensure_audience_client_scope "rosalind-mcp-audience" "Adds the Rosalind MCP resource audience" "$mcp_resource_url" custom
ensure_audience_client_scope "rosalind-retrieval-audience" "Adds the internal retrieval audience" "rosalind-retrieval"

cimd_profiles_json=$(
	python3 - "$cimd_allow_http_scheme" "$cimd_trusted_domains" "$cimd_restrict_same_domain" "$mcp_resource_url" <<'PY'
import json
import sys

allow_http, domains, restrict, resource_url = sys.argv[1:5]
trusted = [item.strip() for item in domains.split(",") if item.strip()]
resource_indicator_allow_list = [resource_url] if resource_url else []
profile = {
    "profiles": [
        {
            "name": "cimd-profile",
            "description": "OAuth Client ID Metadata Document clients for Rosalind MCP",
            "executors": [
                {
                    "executor": "client-id-metadata-document",
                    "configuration": {
                        "cimd-allow-http-scheme": allow_http,
                        "cimd-allow-permitted-domains": trusted,
                        "cimd-restrict-same-domain": restrict,
                        "cimd-required-properties": ["client_name", "redirect_uris"],
                        "only-allow-confidential-client": "false",
                        "accept-public-client-with-confidential-client-only-grant": "true",
                        "cimd-resource-indicator-allow-list": resource_indicator_allow_list,
                    },
                }
            ],
        }
    ]
}
print(json.dumps(profile))
PY
)
cimd_schemes='["https"]'
if [[ "$cimd_allow_http_scheme" == "true" ]]; then
	cimd_schemes='["https","http"]'
fi
cimd_policies_json=$(
	python3 - "$cimd_trusted_domains" "$cimd_schemes" <<'PY'
import json
import sys

domains, schemes_raw = sys.argv[1:3]
trusted = [item.strip() for item in domains.split(",") if item.strip()]
schemes = json.loads(schemes_raw)
policy = {
    "policies": [
        {
            "name": "cimd-policy",
            "description": "Apply the CIMD profile when client_id is a URL",
            "enabled": True,
            "conditions": [
                {
                    "condition": "client-id-uri",
                    "configuration": {
                        "client-id-uri-scheme": schemes,
                        "client-id-uri-allow-permitted-domains": trusted,
                    },
                }
            ],
            "profiles": ["cimd-profile"],
        }
    ]
}
print(json.dumps(policy))
PY
)
put_admin \
	"${keycloak_http}/admin/realms/rosalind/client-policies/profiles" \
	-H "Content-Type: application/json" \
	--data "$cimd_profiles_json"
put_admin \
	"${keycloak_http}/admin/realms/rosalind/client-policies/policies" \
	-H "Content-Type: application/json" \
	--data "$cimd_policies_json"

for scope_name in basic profile email email:search email:read rosalind-mcp-audience; do
	scope_id=$(scope_id_for_name "$scope_name")
	if [[ -n "$scope_id" ]]; then
		put_admin "${keycloak_http}/admin/realms/rosalind/default-default-client-scopes/${scope_id}"
	fi
done

assign_client_scope() {
	local client_uuid="$1"
	local kind="$2"
	local scope_name="$3"
	local scope_id
	scope_id=$(scope_id_for_name "$scope_name")
	if [[ -z "$scope_id" ]]; then
		echo "Client scope '$scope_name' not found" >&2
		return 1
	fi
	put_admin "${keycloak_http}/admin/realms/rosalind/clients/${client_uuid}/${kind}-client-scopes/${scope_id}"
}

remove_client_scope() {
	local client_uuid="$1"
	local kind="$2"
	local scope_name="$3"
	local scope_id
	scope_id=$(scope_id_for_name "$scope_name")
	if [[ -z "$scope_id" ]]; then
		return 0
	fi
	curl -fsS -o /dev/null -X DELETE \
		-H "Authorization: Bearer $admin_token" \
		"${keycloak_http}/admin/realms/rosalind/clients/${client_uuid}/${kind}-client-scopes/${scope_id}" || true
}

mcp_secret="${ROSALIND_MCP_WORKLOAD_CLIENT_SECRET:-}"
if [[ -z "$mcp_secret" ]]; then
	mcp_secret=$(openssl rand -hex 32)
fi

mcp_workload_json=$(kcadm get clients -r rosalind -q clientId=rosalind-mcp-workload --fields id 2>/dev/null || true)
if [[ "$mcp_workload_json" != *'"id"'* ]]; then
	kcadm create clients -r rosalind \
		-s clientId=rosalind-mcp-workload \
		-s "name=Rosalind MCP Workload" \
		-s enabled=true \
		-s publicClient=false \
		-s standardFlowEnabled=false \
		-s directAccessGrantsEnabled=false \
		-s serviceAccountsEnabled=true \
		-s 'defaultClientScopes=["rosalind-retrieval-audience","retrieval:internal"]' >/dev/null
	mcp_workload_json=$(kcadm get clients -r rosalind -q clientId=rosalind-mcp-workload --fields id)
fi
mcp_workload_id=$(printf '%s' "$mcp_workload_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["id"])')
kcadm update "clients/$mcp_workload_id" -r rosalind \
	-s "secret=$mcp_secret" \
	-s publicClient=false \
	-s standardFlowEnabled=false \
	-s serviceAccountsEnabled=true >/dev/null
assign_client_scope "$mcp_workload_id" default "rosalind-retrieval-audience"
assign_client_scope "$mcp_workload_id" default "retrieval:internal"

mcp_resource_client_json=$(kcadm get clients -r rosalind -q clientId=rosalind-mcp-resource --fields id 2>/dev/null || true)
if [[ "$mcp_resource_client_json" != *'"id"'* ]]; then
	kcadm create clients -r rosalind \
		-s clientId=rosalind-mcp-resource \
		-s "name=Rosalind MCP Resource" \
		-s enabled=true \
		-s publicClient=true \
		-s standardFlowEnabled=false \
		-s directAccessGrantsEnabled=false \
		-s serviceAccountsEnabled=false \
		-s "attributes={\"resource_url\":\"$mcp_resource_url\"}" >/dev/null
	mcp_resource_client_json=$(kcadm get clients -r rosalind -q clientId=rosalind-mcp-resource --fields id)
fi
mcp_resource_client_id=$(printf '%s' "$mcp_resource_client_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["id"])')
kcadm update "clients/$mcp_resource_client_id" -r rosalind \
	-s "name=Rosalind MCP Resource" \
	-s enabled=true \
	-s publicClient=true \
	-s standardFlowEnabled=false \
	-s directAccessGrantsEnabled=false \
	-s serviceAccountsEnabled=false \
	-s "attributes={\"resource_url\":\"$mcp_resource_url\"}" >/dev/null

mcp_client_json=$(kcadm get clients -r rosalind -q clientId=rosalind-mcp --fields id 2>/dev/null || true)
if [[ "$mcp_client_json" != *'"id"'* ]]; then
	kcadm create clients -r rosalind \
		-s clientId=rosalind-mcp \
		-s "name=Rosalind MCP" \
		-s enabled=true \
		-s publicClient=true \
		-s standardFlowEnabled=true \
		-s directAccessGrantsEnabled=false \
		-s serviceAccountsEnabled=false \
		-s consentRequired=true \
		-s 'attributes={"pkce.code.challenge.method":"S256"}' \
		-s 'redirectUris=["http://localhost:6277/*","http://127.0.0.1:6277/*"]' \
		-s 'webOrigins=["http://localhost:6277","http://127.0.0.1:6277"]' \
		-s 'defaultClientScopes=["basic","web-origins","acr","profile","roles","email","rosalind-mcp-audience"]' \
		-s 'optionalClientScopes=["retrieval:search","email:search","email:read"]' >/dev/null
	mcp_client_json=$(kcadm get clients -r rosalind -q clientId=rosalind-mcp --fields id)
fi
mcp_client_id=$(printf '%s' "$mcp_client_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["id"])')
kcadm update "clients/$mcp_client_id" -r rosalind \
	-s "name=Rosalind MCP" \
	-s enabled=true \
	-s publicClient=true \
	-s standardFlowEnabled=true \
	-s directAccessGrantsEnabled=false \
	-s serviceAccountsEnabled=false \
	-s consentRequired=true \
	-s 'attributes={"pkce.code.challenge.method":"S256"}' \
	-s 'redirectUris=["http://localhost:6277/*","http://127.0.0.1:6277/*"]' \
	-s 'webOrigins=["http://localhost:6277","http://127.0.0.1:6277"]' >/dev/null
assign_client_scope "$mcp_client_id" default "rosalind-mcp-audience"
remove_client_scope "$mcp_client_id" default "rosalind-audience"
assign_client_scope "$mcp_client_id" optional "retrieval:search"
assign_client_scope "$mcp_client_id" optional "email:search"
assign_client_scope "$mcp_client_id" optional "email:read"
assign_client_scope "$mcp_client_id" optional "offline_access"
remove_client_scope "$mcp_client_id" optional "rag:query"

mcp_inspector_json=$(kcadm get clients -r rosalind -q clientId=rosalind-mcp-inspector --fields id 2>/dev/null || true)
if [[ "$mcp_inspector_json" != *'"id"'* ]]; then
	kcadm create clients -r rosalind \
		-s clientId=rosalind-mcp-inspector \
		-s "name=Rosalind MCP Inspector" \
		-s enabled=true \
		-s publicClient=true \
		-s standardFlowEnabled=true \
		-s directAccessGrantsEnabled=false \
		-s serviceAccountsEnabled=false \
		-s consentRequired=true \
		-s 'attributes={"pkce.code.challenge.method":"S256"}' \
		-s 'redirectUris=["http://localhost:6274/oauth/callback","http://127.0.0.1:6274/oauth/callback"]' \
		-s 'webOrigins=["http://localhost:6274","http://127.0.0.1:6274"]' \
		-s 'defaultClientScopes=["basic","web-origins","acr","profile","roles","email","rosalind-mcp-audience","email:search","email:read"]' >/dev/null
	mcp_inspector_json=$(kcadm get clients -r rosalind -q clientId=rosalind-mcp-inspector --fields id)
fi
mcp_inspector_id=$(printf '%s' "$mcp_inspector_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["id"])')
kcadm update "clients/$mcp_inspector_id" -r rosalind \
	-s "name=Rosalind MCP Inspector" \
	-s enabled=true \
	-s publicClient=true \
	-s standardFlowEnabled=true \
	-s directAccessGrantsEnabled=false \
	-s serviceAccountsEnabled=false \
	-s consentRequired=true \
	-s 'attributes={"pkce.code.challenge.method":"S256"}' \
	-s 'redirectUris=["http://localhost:6274/oauth/callback","http://127.0.0.1:6274/oauth/callback"]' \
	-s 'webOrigins=["http://localhost:6274","http://127.0.0.1:6274"]' >/dev/null
assign_client_scope "$mcp_inspector_id" default "rosalind-mcp-audience"
assign_client_scope "$mcp_inspector_id" default "email:search"
assign_client_scope "$mcp_inspector_id" default "email:read"
assign_client_scope "$mcp_inspector_id" optional "offline_access"
remove_client_scope "$mcp_inspector_id" default "rosalind-audience"

key_dir="$HOME/.rosalind/mcp/keys"
mkdir -p "$key_dir"
chmod 700 "$key_dir"
if [[ ! -f "$key_dir/internal_context_private.pem" ]]; then
	openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 \
		-out "$key_dir/internal_context_private.pem" 2>/dev/null
	openssl rsa -in "$key_dir/internal_context_private.pem" -pubout \
		-out "$key_dir/internal_context_public.pem" 2>/dev/null
fi
chmod 600 "$key_dir/internal_context_private.pem"
chmod 644 "$key_dir/internal_context_public.pem"

update_env() {
	local path="$1"
	shift
	python3 - "$path" "$@" <<'PY'
import sys
from pathlib import Path

path = Path(sys.argv[1])
pairs = sys.argv[2:]
updates = dict(pair.split("=", 1) for pair in pairs)
lines = path.read_text().splitlines() if path.exists() else []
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
}

if [[ ! -f mcp/.env ]]; then
	cp mcp/.env.example mcp/.env
fi
update_env mcp/.env \
	"ROSALIND_MCP_WORKLOAD_CLIENT_SECRET=$mcp_secret" \
	"ROSALIND_MCP_INTERNAL_PRIVATE_KEY_PATH=$key_dir/internal_context_private.pem" \
	"ROSALIND_MCP_KEYCLOAK_AUDIENCE=$mcp_resource_url"
chmod 600 mcp/.env

if [[ ! -f retrieval/.env ]]; then
	cp retrieval/.env.example retrieval/.env
fi
update_env retrieval/.env \
	"ROSALIND_RET_INTERNAL_AUTH_ENABLED=true" \
	"ROSALIND_RET_INTERNAL_ISSUER=rosalind-mcp" \
	"ROSALIND_RET_INTERNAL_AUDIENCE=rosalind-retrieval" \
	"ROSALIND_RET_INTERNAL_PUBLIC_KEY_PATH=$key_dir/internal_context_public.pem" \
	"ROSALIND_RET_WORKLOAD_AUDIENCE=rosalind-retrieval" \
	"ROSALIND_RET_ENFORCE_CONNECTOR_GRANT=true"
chmod 600 retrieval/.env

if [[ -f .env ]]; then
	update_env .env \
		"ROSALIND_MCP_WORKLOAD_CLIENT_SECRET=$mcp_secret" \
		"ROSALIND_MCP_INTERNAL_PRIVATE_KEY_PATH=$key_dir/internal_context_private.pem" \
		"ROSALIND_RET_INTERNAL_PUBLIC_KEY_PATH=$key_dir/internal_context_public.pem"
fi

if ! workload_token_response=$(curl -fsS -X POST \
	"${keycloak_http}/realms/rosalind/protocol/openid-connect/token" \
	-d grant_type=client_credentials \
	-d client_id=rosalind-mcp-workload \
	--data-urlencode "client_secret=$mcp_secret" \
	-d scope=retrieval:internal); then
	echo "MCP workload token request failed" >&2
	exit 1
fi
if ! printf '%s' "$workload_token_response" | python3 -c '
import base64
import json
import sys

payload = json.load(sys.stdin)
token = payload.get("access_token", "")
if not isinstance(token, str) or not token:
    raise SystemExit("token response did not include an access token")
part = token.split(".")[1]
part += "=" * (-len(part) % 4)
claims = json.loads(base64.urlsafe_b64decode(part))
aud = claims.get("aud") or []
if isinstance(aud, str):
    aud = [aud]
scopes = str(claims.get("scope") or "").split()
if "rosalind-retrieval" not in aud or "retrieval:internal" not in scopes:
    print(
        "rosalind-mcp-workload token is missing aud=rosalind-retrieval or "
        f"scope=retrieval:internal (aud={aud}, scope={scopes})",
        file=sys.stderr,
    )
    raise SystemExit(1)
'; then
	echo "MCP workload token verification failed: check the rosalind-retrieval client and rosalind-retrieval-audience mapper" >&2
	exit 1
fi

echo "MCP workload secret and internal-context key written to mcp/.env, retrieval/.env and .env"
