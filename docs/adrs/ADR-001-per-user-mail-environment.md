# ADR-001: Per-user isolated mail environments with shared webmail

- **Status:** Proposed — pending two-user proof of concept
- **Date:** 2026-12-03
- **Decision owners:** Rosalind architecture
- **Scope:** Mail infrastructure, browser access, provisioning, and tenant isolation

## TL;DR

Provision a dedicated Stalwart instance and dedicated persistence boundary for each Rosalind user, while operating a shared Bulwark Full webmail deployment. Keep a central control plane as the source of truth for user-to-environment mapping and lifecycle. Use standard ingress/reverse-proxy infrastructure where possible; do not build a custom Stalwart storage/database gateway.

**Important unresolved implementation point:** Bulwark's browser talks directly to Stalwart over JMAP. Bulwark is not a mail-data proxy. Its documented multi-server configuration is a fixed list and domain-based selection, which is not sufficient by itself to dynamically select one Stalwart per Rosalind account when all users share the same email domain. The routing mechanism must be proven in a two-user PoC before this ADR is Accepted.

## Context

Rosalind aims to give each user a distinct, controlled personal-data environment. Mail is an early service and should preserve a strong tenant boundary rather than relying solely on logical mailbox separation inside a shared database.

The design needs to:

- provision a mail environment automatically when an account is created;
- map authenticated Rosalind identity to exactly one authorized environment;
- expose webmail without requiring a separate Bulwark deployment per user;
- isolate each user's mail persistence and lifecycle;
- support reliable inbound SMTP delivery, including when a user's environment is stopped or temporarily unavailable;
- leave room for future user-controlled/self-hosted environments and data-access policy enforcement;
- avoid an invasive fork or custom storage backend for Stalwart.

## Decision

### 1. Isolation boundary

Each Rosalind user receives a dedicated Stalwart instance and a dedicated persistence boundary. No Stalwart process is shared across Rosalind users in the initial architecture.

The persistence configuration is per environment and may use Stalwart-supported backends. SQLite is an option for a small, single-node deployment; it is not a mandatory choice. Stalwart also supports RocksDB, PostgreSQL, MySQL/MariaDB and FoundationDB, with backend suitability depending on deployment and clustering requirements.

Isolation includes, at minimum:

- separate Stalwart process/container and configuration;
- separate database/data-store namespace or database/file;
- separate blob/object storage namespace or volume;
- separate secrets and credentials;
- separate backup, restore, deletion and lifecycle operations;
- network policy preventing one user's service from reaching another user's private environment.

### 2. Shared webmail

Operate one shared **Bulwark Full** deployment for Rosalind users, subject to the routing PoC. Bulwark serves the web application and login experience; it is not treated as a reverse proxy for mailbox traffic.

The browser communicates directly with the selected Stalwart JMAP endpoint for mail, calendars, contacts and files. Consequently, routing, authentication, TLS, CORS/origin policy and endpoint discovery must be designed for browser-to-Stalwart traffic—not only Bulwark-server-to-Stalwart traffic.

Bulwark Lite is not the default choice because the managed deployment is expected to benefit from the full server-side configuration and OIDC capabilities. This does not change the direct-browser-JMAP constraint.

### 3. Identity and environment registry

The control plane owns the authoritative mapping:

`(identity issuer, subject) -> Rosalind account -> environment ID -> private service endpoints`

Keycloak is the identity provider. The control plane—not the browser—resolves the environment. Client-provided tenant IDs, hostnames or endpoint URLs are never accepted as authorization decisions.

The environment registry stores lifecycle state (for example `provisioning`, `ready`, `suspended`, `failed`, `deleting`) and endpoint/secret references. Secrets themselves should be stored in a secrets manager or protected secret store, not returned in public configuration or exposed to the browser.

### 4. Provisioning and lifecycle

Use a durable orchestration workflow (Temporal is the current candidate) to provision and reconcile environments. The control plane initiates the workflow; orchestration is not embedded in the request-serving gateway.

Ready environments are route-reconciled as well: the worker reasserts the shared gateway's attachment to every ready environment network on startup and on the reconcile interval. If an upstream environment is temporarily unreachable, the gateway returns a retryable `503` with CORS/`Retry-After` rather than an opaque 500.

A provisioning workflow should:

1. Create or reserve the Rosalind account/environment record idempotently.
2. Allocate isolated compute, network identity and storage.
3. Provision the Stalwart instance and its data/blob stores.
4. Configure domain/account, TLS and authentication integration.
5. Register private endpoints and health checks in the environment registry.
6. Run readiness and isolation checks.
7. Mark the environment `ready` only after checks pass; otherwise record failure and retry/compensate safely.

Suspension, deletion, backup and restore are explicit lifecycle workflows. Deletion must include a defined retention/confirmation policy and must not be implemented as an untracked container removal.

### 5. JMAP ingress and routing

Stalwart instances remain private by default. A shared ingress/reverse-proxy tier may expose the authorized JMAP service, but routing must be based on a server-validated identity or an opaque, unforgeable environment route—not on an arbitrary user-supplied tenant header.

The exact browser-facing endpoint model is intentionally left open pending PoC:

- **Option A — per-environment hostname:** a stable tenant-specific JMAP hostname routed by standard ingress to that user's private Stalwart. The hostname is a routing key, not proof of authorization; Stalwart still authenticates the user.
- **Option B — shared JMAP gateway:** a protocol-aware gateway that maps validated authenticated identity to an environment and forwards JMAP requests. This is more complex and requires careful handling of JMAP session discovery, API requests, uploads/downloads, streaming/EventSource and auth semantics.

Do not assume that a generic path-based reverse proxy or a Bulwark server-side proxy solves this. Do not expose all per-user endpoints through a public, unauthenticated server list.

### 6. SMTP ingress

Treat inbound SMTP as a separate path from browser JMAP. A shared SMTP edge/MTA may accept mail for Rosalind domains, resolve recipients through the control-plane directory, and deliver to the corresponding Stalwart instance.

Delivery must use a durable queue with retry/backoff and dead-letter/operational handling. It must not depend on synchronously cold-starting a user's environment while an external SMTP sender is waiting. The exact MTA and routing integration are implementation choices, not decided by this ADR.

Outbound SMTP, IMAP access by third-party clients, and custom client endpoint routing require separate validation/design. They are not implicitly solved by the JMAP gateway.

## Architecture sketch

```text
                         +----------------------+
                         |       Keycloak       |
                         +----------+-----------+
                                    |
Browser ---> Rosalind portal / shared Bulwark Full
   |                                |
   | direct JMAP                    | control-plane/admin calls
   v                                v
Shared JMAP ingress (candidate)   Rosalind Control Plane
   |                                |  account/environment registry
   | identity-bound route           |  provisioning API
   v                                v
+-------------------+          Temporal workflows
| User environment  |                |
| Stalwart instance |<---------------+
| isolated datastore|
| isolated blobs    |
+-------------------+

Internet SMTP ---> durable SMTP edge/queue ---> recipient lookup ---> user's Stalwart
```

The drawing is conceptual. Bulwark's application server does not sit in the direct browser JMAP data path.

## Alternatives considered

### A. One shared Stalwart instance and shared datastore

**Rejected for initial architecture.** Lower operational overhead, but does not meet the chosen per-user infrastructure/data isolation objective. Stalwart Enterprise multi-tenancy can provide logical tenant separation, but it is not equivalent to a dedicated process and per-user database/storage boundary.

### B. One Stalwart process with a custom tenant-aware database/storage gateway

**Rejected.** Stalwart configures its data stores at process/server level. A conventional connection pooler such as PgBouncer does not route individual mailbox operations into separate tenant databases based on application-level mailbox identity. Building a custom Stalwart storage backend or protocol-aware storage shim would be invasive, costly to maintain and likely to become a critical correctness/security component.

### C. One Bulwark deployment per user

**Not selected.** It would make endpoint configuration straightforward but multiplies webmail deployment/configuration and operational overhead. Reconsider only if the shared Bulwark routing model proves infeasible or isolation requirements demand it.

### D. Shared Bulwark with a static `JMAP_SERVERS` list

**Not sufficient as the final tenant-routing mechanism.** Bulwark documents a fixed list of servers and optional auto-selection by exact email domain. That is suitable for server sharding by domain, but Rosalind may have many users on the same domain and a per-user Stalwart. A growing list of user-specific URLs also creates configuration/public-disclosure and operational concerns. Do not rely on this without proving a secure and maintainable mapping.

### E. Per-user node agent plus Cedar/OPA policy enforcement from day one

**Deferred.** This may become relevant for user-owned nodes or fine-grained data-sharing policy. However, a policy engine is not itself a JMAP enforcement point. Enforcement is meaningful only if all relevant data paths pass through a protocol-aware policy enforcement point; direct browser-to-Stalwart requests would otherwise bypass it. Start with infrastructure isolation and centralized identity/routing, then introduce policy enforcement at defined access boundaries.

## Security requirements

- **Fail closed:** unknown identity, missing registry mapping, suspended environment, or unavailable authorization context must not route to a default tenant.
- **No client-controlled tenant authority:** user-supplied `tenant`, `environment`, `Host`, forwarded headers or endpoint values cannot override server-side identity resolution.
- **Trusted proxy chain:** strip inbound forwarding/auth headers at the edge and set canonical values; prevent direct access to private Stalwart endpoints.
- **Backend authentication remains mandatory:** routing to an environment does not grant mailbox access. Stalwart validates credentials/tokens.
- **OIDC validation:** validate issuer, audience, signature, expiry and subject; verify the Stalwart integration supports the intended Keycloak flow and preserves the correct user identity. Do not assume Rosalind portal tokens are automatically valid JMAP tokens.
- **Origin/CORS:** configure narrowly for the actual Bulwark and JMAP origins. Avoid permissive wildcard origins with credentials.
- **Secret isolation:** per-environment credentials and secrets must not appear in Bulwark's public `/api/config`, logs, browser-visible configuration or another user's environment.
- **Tenant-aware observability:** logs and metrics may include opaque environment IDs, but avoid message content, credentials and sensitive personal data.
- **Lifecycle safety:** suspended/deleting environments must be denied at routing and mail-delivery layers; queued mail follows explicit retry/retention rules.
- **Auditability:** record provisioning, routing authorization failures, administrative access, restore and deletion events.

## Consequences

### Benefits

- Stronger infrastructure and persistence separation than shared logical tenancy.
- Clear ownership and lifecycle boundary for each user's mail environment.
- Easier future migration toward user-controlled/self-hosted environments.
- Avoids a custom Stalwart storage backend.
- Shared Bulwark reduces duplicated webmail deployment management if routing can be made secure and operationally sound.

### Costs and risks

- Higher per-user compute, storage, backup and monitoring overhead.
- Provisioning, upgrades, migrations and fleet operations become control-plane responsibilities.
- A large number of Stalwart instances requires image/version orchestration, capacity controls and automated recovery.
- Shared Bulwark does not eliminate the need for direct JMAP endpoint routing and browser security configuration.
- Keycloak/OIDC-to-Stalwart integration and shared-domain tenant routing remain unproven.
- SMTP ingress, outbound mail reputation, IP/domain management and abuse controls are separate substantial concerns.

## Proof of concept and acceptance criteria

Build a two-user test with one Keycloak realm, one shared Bulwark Full deployment, two Stalwart instances, and two independent persistence sets.

The PoC must demonstrate:

1. User A's authenticated session resolves only to environment A; user B only to B.
2. Forged tenant IDs, host headers, forwarded headers and environment route values cannot cross-route.
3. Browser JMAP works end-to-end: session discovery, API calls, upload/download, attachments, search and push/EventSource where used.
4. Stalwart authentication independently rejects credentials/tokens for the other user.
5. A stopped, suspended or missing environment fails closed without falling back to another environment.
6. Bulwark public configuration reveals no private per-user endpoint inventory or secrets.
7. Keycloak OIDC flow, token audience/subject mapping, logout and session expiry behave as intended.
8. SMTP edge queues and retries delivery while the target environment is unavailable, then delivers to the correct recipient after recovery.
9. Provisioning and teardown are idempotent and leave no cross-user storage, credentials or network access.
10. Backup and restore of user A can be performed without reading or modifying user B's data.

**Acceptance gate:** If shared Bulwark cannot select the correct per-user JMAP endpoint without exposing a mutable/static tenant directory or creating an unsafe custom proxy, revisit the UI deployment model (including per-user webmail routing) rather than weakening isolation.

## Implementation sequence

1. Implement account/environment registry and lifecycle state model.
2. Define the Stalwart environment contract (container/image, storage, secrets, health/readiness, private endpoint).
3. Automate provisioning and teardown with durable workflows.
4. Stand up two isolated Stalwart instances and validate supported storage/auth configurations.
5. Prototype candidate JMAP routing approaches with shared Bulwark Full; capture all protocol endpoints and browser traffic.
6. Implement durable SMTP recipient routing and queue semantics separately.
7. Add isolation, fail-closed and cross-tenant negative tests to CI.
8. Decide and document the production endpoint model; update this ADR to **Accepted** or **Superseded**.

## Sources

- Bulwark, [Requirements and sizing — browser-to-Stalwart traffic](https://www.bulwarkmail.org/docs/deployment/requirements): browser accesses JMAP directly; Bulwark server does not proxy mail data.
- Bulwark, [Running Bulwark for customers](https://bulwarkmail.org/docs/deployment/hosting-providers): fixed multi-server list, exact-domain auto-pick, public configuration disclosure considerations.
- Bulwark, [Environment reference](https://bulwarkmail.org/docs/getting-started/configuration/environment-reference): `JMAP_SERVERS`, `JMAP_SERVER_AUTO_PICK_BY_DOMAIN`, `ALLOW_CUSTOM_JMAP_ENDPOINT`.
- Bulwark, [Configuration and authentication](https://bulwarkmail.org/docs/getting-started/configuration): JMAP auth modes, CORS and endpoint configuration.
- Stalwart, [Data store backends](https://www.stalwart.email/docs/storage/data/): supported data-store choices.
- Stalwart, [SQLite backend](https://stalw.art/docs/storage/backends/sqlite/): SQLite is embedded/single-node and not shared by multiple Stalwart nodes.
- Stalwart, [Choosing a database](https://stalw.art/docs/install/store/): backend trade-offs for single-node versus cluster deployment.
- Stalwart, [Integrations](https://www.stalwart.email/integrations/): OIDC/SQL directory and storage ecosystem overview.

## Open questions

- What is the preferred stable per-user JMAP endpoint: tenant hostname, opaque route token, or protocol-aware shared gateway?
- Can Keycloak act as the intended Stalwart authentication authority for the selected deployment/edition, or is a separate credential/token bridge required?
- What is the initial SMTP edge/MTA and how does recipient lookup integrate with the environment registry?
- Which Stalwart persistence combination is appropriate for the first production tier (embedded datastore plus isolated blob volume, or external database/object storage)?
- What are the per-user idle/suspend policies, cold-start expectations and SMTP queue retention limits?
- Which mail-client protocols are in MVP: JMAP web only, or IMAP/SMTP for external clients?
