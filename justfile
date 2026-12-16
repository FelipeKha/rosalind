# Rosalind project task runner
#
# Run `just` to see available recipes.

set dotenv-load := true


# ==============================================================================
# General
# ==============================================================================

default:
    @just --list


# ==============================================================================
# Infrastructure (PostgreSQL + SeaweedFS via docker-compose)
# ==============================================================================

# Launch the local stack:
#   just up             — email + RAG
#   just up email       — email service stack (docker compose)
#   just up rag         — host Metal TEI + retrieval, RAG, and MCP containers
up target="all":
    @case "{{target}}" in email|rag|all) ;; *) echo "usage: just up [email|rag]" >&2; exit 2 ;; esac
    @if [ "{{target}}" != "rag" ]; then just up-email; fi
    @if [ "{{target}}" != "email" ]; then just up-rag; fi

# Shared local-edge CA and Keycloak bootstrap (idempotent).
_bootstrap-dev:
    [ -f infra/caddy/certs/rootCA.pem ] && { mkdir -p "$HOME/.rosalind/ca"; cp infra/caddy/certs/rootCA.pem "$HOME/.rosalind/ca/rootCA.pem"; } || true
    docker compose up -d --wait keycloak-db keycloak
    ./keycloak/scripts/bootstrap-dev.sh

# Launch the email service stack and shared infrastructure via docker compose.
up-email:
    just _bootstrap-dev
    docker compose up -d --wait postgres seaweedfs mail-postgres mail-seaweedfs temporal-postgres temporal temporal-ui
    just _ensure-ui
    docker compose up -d control-plane-migrate control-plane-worker control-plane-api jmap-gateway bulwark caddy
    docker compose up -d --wait postfix-dovecot postfix-ingress postfix-egress
    @./scripts/doctor.sh || true

# Launch host Metal TEI and the retrieval, RAG, and MCP containers.
up-rag:
    @command -v text-embeddings-router >/dev/null || { echo "text-embeddings-router not found; run 'just tei-install' first" >&2; exit 1; }
    just _bootstrap-dev
    ./scripts/tei-up.sh
    just _ensure-ui
    docker compose up -d --wait control-plane-api caddy
    docker compose up -d --build --wait retrieval rag mcp source-integration content-processing indexing

# Build the static Next.js UI before Caddy serves it.
_ensure-ui:
    @test -d rosalind-app/node_modules || { echo "UI dependencies missing; run 'just ui-install' first" >&2; exit 1; }
    @if [ ! -f rosalind-app/out/index.html ] || [ -n "$$(find rosalind-app/src rosalind-app/package.json rosalind-app/next.config.ts -newer rosalind-app/out/index.html 2>/dev/null)" ]; then cd rosalind-app && npm run build; fi

ui-install:
    cd rosalind-app && npm ci

ui-build:
    cd rosalind-app && npm run build

ui-dev:
    cd rosalind-app && npm run dev

ui-check:
    cd rosalind-app && npm run lint && npm run typecheck && npm run build

# Install native TEI with Metal acceleration (Apple Silicon).
tei-install:
    brew install text-embeddings-inference

# Start/stop host Metal TEI for local query embeddings.
tei-up:
    ./scripts/tei-up.sh

tei-down:
    ./scripts/tei-down.sh

# Diagnose the local stack (rosalind.test edge, Keycloak, gateway, Bulwark, onboarding API)
doctor:
    ./scripts/doctor.sh

# Show onboarding API logs
app-logs:
    docker compose logs -f control-plane-api

# Rebuild/restart the local edge and onboarding API
edge-up:
    docker compose up -d --build control-plane-api caddy

edge-down:
    docker compose stop caddy control-plane-api

# Configure Keycloak clients and write the Bulwark OAuth/session secrets.
keycloak-bootstrap:
    ./keycloak/scripts/bootstrap-dev.sh

# Show recent Keycloak registration errors (dev)
keycloak-events:
    docker compose exec -T keycloak /opt/keycloak/bin/kcadm.sh config credentials --server http://localhost:8080 --realm master --user "${KEYCLOAK_ADMIN_USER:-admin}" --password "${KEYCLOAK_ADMIN_PASSWORD:-admin}" >/dev/null
    docker compose exec -T keycloak /opt/keycloak/bin/kcadm.sh get events -r rosalind -q type=REGISTER_ERROR --fields type,error,time,clientId,userId

# DESTRUCTIVE: reset all dev mail environments, control identities, Keycloak
# users and Bulwark sessions. Rosalind raw-data volumes are preserved.
reset-dev *ARGS:
    ./scripts/reset-dev.sh {{ARGS}}

down:
    ./scripts/tei-down.sh
    docker compose down

migrate:
    cd backend && just migrate

dev:
    just up
    cd backend && uv sync --group ml
    cd backend && just migrate
    cd backend && just serve
dev-mcp:
    just up
    cd backend && uv sync --group ml
    cd backend && just migrate
    cd backend && just mcp-serve


# ==============================================================================
# Mail environments + Bulwark
# ==============================================================================

# Show running per-user Stalwart environments
mail-ps:
    docker ps --filter name=rosalind-mail-

# Show the shared SMTP edge services
mail-smtp-ps:
    docker compose ps postfix-ingress postfix-egress postfix-dovecot

# Inspect both Postfix queues
mail-queues:
    docker compose exec -T postfix-ingress mailq
    docker compose exec -T postfix-egress mailq

postfix-ingress-logs:
    docker compose logs -f postfix-ingress

postfix-egress-logs:
    docker compose logs -f postfix-egress

postfix-dovecot-logs:
    docker compose logs -f postfix-dovecot

# End-to-end SMTP smoke test (inbound, outbound sink, and A->B)
mail-smoke:
    ./scripts/mail-smoke.sh

bulwark-up:
    docker compose up -d bulwark

bulwark-down:
    docker compose stop bulwark

bulwark-logs:
    docker compose logs -f bulwark

bulwark-smoke:
    cd bulwark && just smoke

bulwark-check:
    cd bulwark && just check


# ==============================================================================
# Backend
# ==============================================================================

backend-install:
    cd backend && uv sync

backend-install-ml:
    cd backend && uv sync --group ml

backend-format:
    cd backend && just format

backend-lint:
    cd backend && just lint

backend-typecheck:
    cd backend && just typecheck

backend-test:
    cd backend && just test

backend-security:
    cd backend && just security

backend-check:
    cd backend && just check

backend-serve:
    cd backend && just serve

backend-mcp-serve:
    cd backend && just mcp-serve


# ==============================================================================
# Source integration service (compute plane)
# ==============================================================================

source-integration-install:
    cd source-integration && uv sync

source-integration-format:
    cd source-integration && just format

source-integration-lint:
    cd source-integration && just lint

source-integration-typecheck:
    cd source-integration && just typecheck

source-integration-test:
    cd source-integration && just test

source-integration-check:
    cd source-integration && just check

# Read-only JMAP probe. Requires ROSALIND_SI_JMAP_BASE_URL/USERNAME/PASSWORD to
# point at a provisioned mail environment (there is no default local stack).
source-integration-jmap-probe:
    cd source-integration && just jmap-probe

# Start/stop the shared Temporal stack (auto-setup + UI on :8233)
source-integration-temporal-up:
    docker compose up -d temporal temporal-ui

source-integration-temporal-down:
    docker compose stop temporal temporal-ui

source-integration-worker:
    cd source-integration && just worker

source-integration-migrate:
    cd source-integration && just migrate


# ==============================================================================
# Shared contracts
# ==============================================================================

contracts-install:
    cd contracts && uv sync

contracts-format:
    cd contracts && just format

contracts-lint:
    cd contracts && just lint

contracts-typecheck:
    cd contracts && just typecheck

contracts-test:
    cd contracts && just test

contracts-check:
    cd contracts && just check


# ==============================================================================
# Shared identity
# ==============================================================================

identity-install:
    cd identity && uv sync

identity-format:
    cd identity && just format

identity-lint:
    cd identity && just lint

identity-typecheck:
    cd identity && just typecheck

identity-test:
    cd identity && just test

identity-check:
    cd identity && just check


# ==============================================================================
# Content processing service (compute plane)
# ==============================================================================

content-processing-install:
    cd content-processing && uv sync

content-processing-format:
    cd content-processing && just format

content-processing-lint:
    cd content-processing && just lint

content-processing-typecheck:
    cd content-processing && just typecheck

content-processing-test:
    cd content-processing && just test

content-processing-check:
    cd content-processing && just check

content-processing-migrate:
    cd content-processing && just migrate

content-processing-worker:
    cd content-processing && just worker


# ==============================================================================
# Indexing service (compute plane)
# ==============================================================================

indexing-install:
    cd indexing && uv sync

indexing-install-ml:
    cd indexing && uv sync --group ml

indexing-format:
    cd indexing && just format

indexing-lint:
    cd indexing && just lint

indexing-typecheck:
    cd indexing && just typecheck

indexing-test:
    cd indexing && just test

indexing-check:
    cd indexing && just check

indexing-migrate:
    cd indexing && just migrate

indexing-worker:
    cd indexing && just worker

indexing-worker-ml:
    cd indexing && just worker-ml

# Backfill the configured profiles for an environment
indexing-reindex *ARGS:
    cd indexing && just reindex {{ARGS}}

# Explicitly activate the configured profiles for retrieval
indexing-activate *ARGS:
    cd indexing && just activate {{ARGS}}

# Report index inconsistencies for an environment
indexing-reconcile *ARGS:
    cd indexing && just reconcile {{ARGS}}


# ==============================================================================
# Retrieval service (compute plane)
# ==============================================================================

retrieval-install:
    cd retrieval && uv sync

retrieval-install-ml:
    cd retrieval && uv sync --group ml

retrieval-format:
    cd retrieval && just format

retrieval-lint:
    cd retrieval && just lint

retrieval-typecheck:
    cd retrieval && just typecheck

retrieval-test:
    cd retrieval && just test

retrieval-check:
    cd retrieval && just check

retrieval-serve:
    cd retrieval && just serve

retrieval-serve-ml:
    cd retrieval && just serve-ml


# ==============================================================================
# RAG service (compute plane)
# ==============================================================================

rag-install:
    cd rag && uv sync

rag-format:
    cd rag && just format

rag-lint:
    cd rag && just lint

rag-typecheck:
    cd rag && just typecheck

rag-test:
    cd rag && just test

rag-check:
    cd rag && just check

rag-serve:
    cd rag && just serve


# ==============================================================================
# MCP connector (compute plane)
# ==============================================================================

mcp-install:
    cd mcp && uv sync

mcp-format:
    cd mcp && just format

mcp-lint:
    cd mcp && just lint

mcp-typecheck:
    cd mcp && just typecheck

mcp-test:
    cd mcp && just test

mcp-check:
    cd mcp && just check

mcp-serve:
    cd mcp && just serve


# ==============================================================================
# JMAP gateway (identity-bound routing to per-user Stalwart)
# ==============================================================================

jmap-gateway-install:
    cd jmap-gateway && uv sync

jmap-gateway-format:
    cd jmap-gateway && just format

jmap-gateway-lint:
    cd jmap-gateway && just lint

jmap-gateway-typecheck:
    cd jmap-gateway && just typecheck

jmap-gateway-test:
    cd jmap-gateway && just test

jmap-gateway-check:
    cd jmap-gateway && just check

# Rebuild/restart the gateway (per-user environments attach to it)
jmap-gateway-up:
    docker compose up -d --build jmap-gateway

jmap-gateway-down:
    docker compose stop jmap-gateway

jmap-gateway-logs:
    docker compose logs -f jmap-gateway


# ==============================================================================
# Database management service (migrations)
# ==============================================================================

control-plane-install:
    cd control-plane && uv sync

control-plane-format:
    cd control-plane && just format

control-plane-lint:
    cd control-plane && just lint

control-plane-typecheck:
    cd control-plane && just typecheck

control-plane-test:
    cd control-plane && just test

control-plane-check:
    cd control-plane && just check

control-plane-migrate:
    cd control-plane && just migrate

# Create the control-plane database (if missing) and run its migrations
control-plane-bootstrap:
    cd control-plane && uv run python scripts/bootstrap_database.py
    cd control-plane && just migrate


# ==============================================================================
# Policy service
# ==============================================================================

policy-migrate:
    cd backend && just policy-migrate

policy-serve:
    cd backend && just policy-serve


# ==============================================================================
# CLI
# ==============================================================================

cli-install:
    cd cli && uv sync

# Install the CLI as an editable `uv` tool so `rosalind` is on PATH
cli-tool-install:
    uv tool install --editable ./cli

cli-format:
    cd cli && just format

cli-lint:
    cd cli && just lint

cli-typecheck:
    cd cli && just typecheck

cli-test:
    cd cli && just test

cli-security:
    cd cli && just security

cli-check:
    cd cli && just check

cli-run *ARGS:
    cd cli && just run {{ARGS}}


# ==============================================================================
# End-to-end tests
# ==============================================================================

e2e-install:
    cd e2e && uv sync

e2e-test:
    cd e2e && uv run pytest -m "not rag"

e2e-test-rag:
    just backend-install-ml
    cd e2e && uv run pytest -m rag


# ==============================================================================
# Shell scripts
# ==============================================================================

shellcheck:
    find . -type f -name '*.sh' -not -path './.git/*' -not -path '*/.venv/*' -exec shellcheck {} +

shfmt:
    find . -type f -name '*.sh' -not -path './.git/*' -not -path '*/.venv/*' -exec shfmt -d {} +


# ==============================================================================
# Docker
# ==============================================================================

docker-lint:
    hadolint backend/Dockerfile
    hadolint control-plane/Dockerfile
    hadolint control-plane/Dockerfile.api
    hadolint jmap-gateway/Dockerfile

docker-scan:
    docker build --pull -t rosalind backend
    trivy image --exit-code 1 --severity CRITICAL,HIGH --ignore-unfixed rosalind

containers: docker-lint docker-scan


# ==============================================================================
# Secrets
# ==============================================================================

secrets:
    gitleaks git .


# ==============================================================================
# Quality gates
# ==============================================================================

check:
    just backend-format
    just backend-check
    just contracts-check
    just identity-check
    just control-plane-check
    just jmap-gateway-check
    just source-integration-check
    just content-processing-check
    just indexing-check
    just retrieval-check
    just rag-check
    just mcp-check
    just cli-format
    just cli-check
    just bulwark-check
    just shellcheck
    just shfmt
    just containers
    just secrets
    just e2e-test

ci:
    just backend-check
    just contracts-check
    just identity-check
    just control-plane-check
    just jmap-gateway-check
    just source-integration-check
    just content-processing-check
    just indexing-check
    just retrieval-check
    just rag-check
    just mcp-check
    just cli-check
    just bulwark-check
    just e2e-test
    just shellcheck
    just shfmt
