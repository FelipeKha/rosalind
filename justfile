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

up:
    docker compose up -d

# Seed local beta users and the Bulwark OAuth/session secrets.
keycloak-bootstrap:
    ./keycloak/scripts/bootstrap-dev.sh

down:
    docker compose down

migrate:
    cd backend && just migrate

dev:
    docker compose up -d
    cd backend && uv sync --group ml
    cd backend && just migrate
    cd backend && just serve
dev-mcp:
    docker compose up -d
    cd backend && uv sync --group ml
    cd backend && just migrate
    cd backend && just mcp-serve


# ==============================================================================
# Local email server + Bulwark
# ==============================================================================

# Start the mail stack (provisions accounts on first run)
mail-up:
    cd email-server && just up

# Stop the mail stack (keeps volumes)
mail-down:
    cd email-server && just down

# Force (re)provisioning of Stalwart domains, accounts and listeners
mail-init:
    cd email-server && just init

mail-logs:
    cd email-server && just logs

mail-smoke:
    cd email-server && just smoke

# Prove Stalwart accepts Keycloak tokens over IMAP/SMTP XOAUTH2
mail-oauth-smoke:
    cd email-server && just oauth-smoke

# Enable Keycloak as the Stalwart authentication directory
mail-enable-oidc:
    cd email-server && just enable-oidc

# Enable browser-facing JMAP CORS for Bulwark
mail-enable-bulwark:
    cd email-server && just enable-bulwark

# Generate the dev TLS certificate required for XOAUTH2
mail-certs:
    cd email-server && just certs

# Provision the read-only JMAP credential used by source-integration.
# Run this before enabling OIDC if re-provisioning an existing stack.
mail-integration-credential *ARGS:
    cd email-server && just integration-credential {{ARGS}}

# Delete all local email data (irreversible)
mail-reset:
    cd email-server && just reset

mail-check:
    cd email-server && just check

# Start Keycloak, the mail stack, then Bulwark
mail-dev:
    docker compose up -d
    ./keycloak/scripts/bootstrap-dev.sh
    cd email-server && just up
    cd bulwark && just up

bulwark-up:
    cd bulwark && just up

bulwark-down:
    cd bulwark && just down

bulwark-logs:
    cd bulwark && just logs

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

# Read-only JMAP probe against the local Stalwart stack
source-integration-jmap-probe:
    cd source-integration && just jmap-probe

# Start/stop the local Temporal stack (auto-setup + UI on :8233)
source-integration-temporal-up:
    cd source-integration && just temporal-up

source-integration-temporal-down:
    cd source-integration && just temporal-down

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

jmap-gateway-serve:
    cd jmap-gateway && just serve

# Run the gateway in Docker (must be running for per-user mail environments)
jmap-gateway-up:
    cd jmap-gateway && docker compose up -d --build

jmap-gateway-down:
    cd jmap-gateway && docker compose down

jmap-gateway-logs:
    cd jmap-gateway && docker compose logs -f jmap-gateway

# Two-user proof of concept: provision Alice + Bob and verify gateway routing
mail-poc:
    cd jmap-gateway && uv run python scripts/poc.py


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
    cd control-plane && uv run python -m rosalind_control_plane bootstrap-database
    cd control-plane && just migrate

# Resolve or create the account for a validated (issuer, subject)
control-plane-ensure-account *ARGS:
    cd control-plane && uv run python -m rosalind_control_plane ensure-account {{ARGS}}

# Bind a validated Keycloak principal to an existing environment:
#   just control-plane-bind-principal --environment <uuid> --issuer <iss> --subject <sub>
control-plane-bind-principal *ARGS:
    cd control-plane && uv run python -m rosalind_control_plane bind-principal {{ARGS}}

# Suspend/reactivate a Rosalind account by internal account id:
#   just control-plane-suspend-account --account <uuid>
control-plane-suspend-account *ARGS:
    cd control-plane && uv run python -m rosalind_control_plane suspend-account {{ARGS}}

control-plane-activate-account *ARGS:
    cd control-plane && uv run python -m rosalind_control_plane activate-account {{ARGS}}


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
    just cli-format
    just cli-check
    just mail-check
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
    just cli-check
    just mail-check
    just bulwark-check
    just e2e-test
    just shellcheck
    just shfmt
