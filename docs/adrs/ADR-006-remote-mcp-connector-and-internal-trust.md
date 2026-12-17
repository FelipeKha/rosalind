# ADR-006: Remote MCP connector and trusted internal request context

- **Status:** Accepted
- **Date:** 2026-12-11
- **Scope:** Online retrieval connector, internal service authentication, per-tenant database credentials

## TL;DR

Rosalind exposes a remote MCP server over Streamable HTTP as the connector
surface for external AI clients. The MCP server is a thin protocol and
authorization adapter: it validates the MCP-audience Keycloak token, checks an
active connector grant and scopes, then calls the internal retrieval API with a
**workload token** plus a short-lived **signed internal context** assertion. It
never connects to a user's database and never forwards the external MCP token.

The Retrieval service independently validates the workload token and the
assertion, re-checks the connector grant and scope, resolves the user's
environment server-side, and connects with a per-tenant, read-only PostgreSQL
role whose password is read from the secret store.

This ADR covers the first vertical slice (email search/read). Contacts,
documents, Vault dynamic credentials, and a bespoke consent UI are deferred.

## Context

`DESIGN.md` already separates the control plane, the personal data plane, and
the compute plane, and requires server-side environment resolution and
least-privilege per-service database roles (ADR-003). The retrieval service
currently authenticates user tokens, resolves an environment, and connects with
an administrative URL. That is sufficient for a trusted first-party client but
not for an external AI client that must be limited to explicitly authorized
data.

The reference plan
`docs/features/rag/rosalind_retrieval_connector_implementation_plan.md` defines
three security boundaries: user→MCP, MCP→internal retrieval, and
retrieval→personal PostgreSQL. This ADR chooses concrete mechanisms for those
boundaries that fit the existing codebase and local stack.

## Decision

### 1. Connector surface

- Expose a new `mcp/` service implementing the MCP Streamable HTTP transport.
- It is a hexagonal adapter: domain/application/ports plus HTTP, Keycloak,
  control-registry, and retrieval-client adapters.
- It publishes OAuth Protected Resource Metadata (RFC 9728) and relies on
  Keycloak for Authorization Server Metadata / OIDC discovery.
- It uses the public `rosalind-mcp` Keycloak client with Authorization Code +
  PKCE (S256). The MVP relies on Keycloak's consent screen; a Rosalind-specific
  consent experience is deferred.

### 2. Scopes and grants

- Enforced scopes: `email:search` (metadata and snippets) and `email:read`
  (bounded full body).
- Connector grants live in `control.connector_grants`, owned by the
  control-plane schema. A grant records the owner account, OAuth client,
  `connection_id`, granted scopes, status, and timestamps.
- A grant is activated lazily on the first successful authenticated MCP request
  for a connection and can be revoked through the control-plane API.
- An active grant is required in addition to a valid token; revocation takes
  effect on the next request.

### 3. MCP → internal retrieval authentication

- The MCP service authenticates to the internal API as a confidential Keycloak
  client (`rosalind-mcp-workload`) and presents an audience-restricted workload
  token (`aud=rosalind-retrieval`).
- On each request it also mints a short-lived RS256 assertion carried in
  `X-Rosalind-Internal-Context`, with `iss=rosalind-mcp`,
  `aud=rosalind-retrieval`, and claims for `account_id`, `keycloak_subject`,
  `connection_id`, `oauth_client_id`, `scopes`, `request_id`, `iat`, `exp`.
- Neither the external MCP token nor a client-supplied value is ever used to
  build this context.
- The internal API validates the workload token, the assertion signature,
  issuer, audience, expiry, and known scopes, then re-checks the connector grant
  and required scope before accessing data.
- If Keycloak Standard Token Exchange V2 becomes available and preserves the
  required claims, it can replace the assertion without changing the internal
  API contract.

### 4. Retrieval → personal PostgreSQL authentication

- The control plane provisions one `retrieval` login role per environment,
  alongside the existing source/content/indexing roles.
- The role receives `CONNECT` only on its own database and `SELECT` only on the
  `source`, `content`, and `indexing` schemas; no write, DDL, role, or
  cross-database access.
- Passwords live in the secret store under `env/<environment_id>/retrieval`;
  only the role name and secret reference are stored in
  `control.environment_service_credentials`.
- The Retrieval service resolves the credential server-side, builds the
  connection URL, enforces `sslmode`, and runs each request in a read-only
  transaction with a statement timeout.
- Engines are cached by `(environment_id, credential_version)` and disposed
  when the credential version changes.

### 5. Audit

- Emit content-free authorization and retrieval events: request id, account,
  connection, client, tool, required scope, allow/deny, returned resource ids,
  result count, and latency.
- Never log tokens, assertions, secrets, email bodies, or connection strings.
- Durable audit storage is deferred; structured logs suffice for the slice.

## Consequences

- The external AI client never receives database coordinates or credentials and
  cannot choose an account, environment, or database.
- Retrieval keeps a single code path for query execution but adds a second,
  independently enforced authorization layer.
- The `retrieval` DB role must be provisioned for existing environments via a
  backfill operation; new environments get it during provisioning.
- Local development may keep the administrative URL fallback behind an explicit
  `database_credential_mode=admin` setting; production must use
  `database_credential_mode=service`.
- The signed assertion introduces a signing key that must be distributed to the
  MCP (private) and retrieval (public) workloads; rotation follows the secret
  store lifecycle.
- The MCP workload needs narrow `INSERT`/`UPDATE` access to
  `control.connector_grants` to activate a grant on first use, and `SELECT` to
  check it. This is the only control-schema write it performs; the owner-facing
  list/revoke API stays in the control plane.
- Client onboarding uses Keycloak's experimental `cimd` feature for OAuth
  Client ID Metadata Documents, with a trusted-domain allowlist and
  PKCE/public-client validation. Pre-registered clients remain supported for
  MCP Inspector, first-party integrations, and clients without CIMD; DCR stays
  disabled. The MCP resource audience is the canonical resource URL
  `https://mcp.rosalind.test/` via the `rosalind-mcp-audience` scope.
