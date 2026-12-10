# Rosalind Retrieval, MCP Connector, and Authentication — Implementation Plan

**Status:** Proposed implementation plan  
**Scope:** Online retrieval path, remote MCP connector, OAuth authorization, internal service authentication, and access from Retrieval to each user's personal PostgreSQL database.

## 1. Objective

Implement a shared, stateless Retrieval capability that lets an external AI client (for example ChatGPT, Claude, or another MCP-capable agent) access only the data that the Rosalind user has authorized.

The implementation must establish and preserve three separate security boundaries:

1. **Agent client → Rosalind MCP:** authenticate the user and identify the OAuth client/connector grant; authorize the requested tools and scopes.
2. **Rosalind MCP → internal RAG/Retrieval API:** authenticate the calling Rosalind workload and pass a narrowly scoped, verified user context. Do not forward the external MCP access token to another resource.
3. **Retrieval service → user's personal PostgreSQL database:** authenticate as a backend workload using a tenant-specific, workload-specific database role and credential obtained server-side.

The external AI client must never receive database credentials, choose a database or environment, or supply an authoritative account identifier.

## 2. Architectural decisions

### 2.1 Decisions for the initial implementation

- Expose Rosalind as a **remote MCP server over Streamable HTTP**. Treat this as the connector surface used by external AI clients.
- Use **Keycloak as the OAuth 2.1 authorization server / identity foundation**, with a Rosalind connector-grant model for per-connection consent, lifecycle, scopes, and audit.
- Use Authorization Code flow with **PKCE (S256)** for public MCP clients. Support pre-registered client IDs and client ID metadata documents where compatible; use Dynamic Client Registration only where needed for compatibility with clients that require it.
- Make the MCP server a thin protocol and authorization adapter. It must not connect directly to user databases.
- Keep Retrieval as a **shared stateless service**. A request is routed to a user's environment only after the user token and connector grant have been validated.
- Use a separate, audience-restricted internal token for MCP-to-RAG/Retrieval calls. Evaluate Keycloak Standard Token Exchange V2 first. Use mTLS or an equivalent workload identity as an additional service-authentication layer.
- Use one PostgreSQL login role per **tenant and workload**. Retrieval receives its own read-only login; it must not reuse indexing, content-processing, source-integration, or administrative credentials.
- Store database credentials in a server-side secrets manager. Keep only a secret reference and non-secret connection metadata in the control-plane registry.
- For the MVP, use static per-tenant Retrieval credentials with an explicit rotation procedure. Design the interface so Vault/OpenBao dynamic credentials can be introduced later.
- Keep the existing per-user database isolation model. A shared Retrieval fleet connects to the relevant personal database; do not deploy one Retrieval service per user.

### 2.2 Responsibility boundaries

| Component | Responsibilities | Must not do |
|---|---|---|
| AI client | Store its OAuth tokens; invoke MCP tools | Select a Rosalind database; submit DB credentials; assert a trusted user/account identity |
| Keycloak | User authentication, OAuth authorization, token issuance, client authentication, token exchange | Own Rosalind-specific connector lifecycle or personal-data authorization policy by itself |
| Connector grant service/store | Record owner, OAuth client, connection/grant ID, consented scopes, status, timestamps, revocation | Store database passwords or email content |
| MCP server | Validate MCP access token; check grant and scopes; expose typed tools; call internal API | Connect to personal PostgreSQL databases; trust client-supplied tenant headers |
| RAG orchestration API | Coordinate retrieval and optional prompt/context construction | Use a shared database role with access to every user database |
| Retrieval service | Enforce user/agent authorization; resolve environment; query the user's personal DB; assemble evidence | Accept arbitrary SQL or caller-selected database coordinates |
| Control plane / environment resolver | Map verified Rosalind account to active environment and secret references | Return secrets to the AI client or expose arbitrary environment lookup |
| Secret manager | Deliver database credentials to authorized workloads; support rotation | Be queried using end-user credentials |
| Personal PostgreSQL DB | Persist that user's source/content/indexing data and enforce DB role permissions | Trust application-level tenant IDs as a substitute for DB authentication |

### 2.3 Logical architecture

```mermaid
flowchart TD
    AI[External AI client / agent]
    KC[Keycloak OAuth Authorization Server]
    MCP[Public Rosalind MCP server\nStreamable HTTP]
    GRANT[(Connector grants / consent store)]
    RAG[Internal RAG API]
    RET[Shared Retrieval service]
    CP[Control-plane environment registry]
    SM[Secret manager]
    DB[(User's personal PostgreSQL database)]

    AI <-->|Authorization Code + PKCE| KC
    AI -->|MCP request + MCP-audience token| MCP
    MCP -->|Validate token / grant status| KC
    MCP --> GRANT
    MCP -->|Internal audience-restricted token + trusted context| RAG
    RAG --> RET
    RET -->|Resolve account → environment| CP
    RET -->|Fetch tenant/workload credential| SM
    RET -->|TLS + tenant-specific read-only role| DB
```

The diagram intentionally separates the connector authorization from database authentication. The OAuth token authorizes access to Rosalind's MCP resource; a PostgreSQL credential authenticates the Retrieval workload to one specific user's database.

## 3. Identity and authorization model

### 3.1 Identities to represent

Keep these identifiers distinct:

- **Rosalind account/user:** the authenticated resource owner. Resolve from the verified token subject (`sub`) or a stable server-side mapping from `sub` to `account_id`.
- **OAuth client:** the registered AI application. It identifies the client software, not necessarily a particular installation.
- **Connector connection/grant:** a Rosalind record representing one user-authorized connection. Use a unique `connection_id` for lifecycle, revocation, and auditing.
- **Rosalind workload identity:** the MCP server, RAG API, or Retrieval service identity used for internal service authentication.
- **Database role:** the workload-specific PostgreSQL identity for one tenant's database.

Do not treat a client-provided `X-AI-Tool` header, user-agent string, MCP client-info object, or caller-supplied `account_id` as authentication. Client metadata can be useful for display and diagnostics, but it is not proof of identity.

### 3.2 Connector grant data model

Implement a persistent connector-grant record. Suggested fields:

```text
connection_id             UUID / opaque ID, primary key
account_id                Rosalind account owner
keycloak_subject           Verified Keycloak sub
oauth_client_id            Registered OAuth client ID
client_display_name        Display metadata; not authorization evidence
client_metadata            Sanitized metadata; untrusted fields labelled as such
granted_scopes             Set of granted Rosalind scopes
status                     pending | active | revoked | expired
created_at                 Timestamp
last_used_at               Timestamp
revoked_at                 Nullable timestamp
revocation_reason          Nullable enum/string
```

Do not assume the OAuth client ID identifies a particular installation. If an AI client supports a stable instance identifier with trustworthy semantics, store it separately and treat it as optional. The `connection_id` identifies the individual Rosalind grant regardless.

### 3.3 Initial permission scopes

Define scopes as enforceable permissions, not merely labels shown in the consent screen. Start with a narrow set, for example:

| Scope | Intended capability |
|---|---|
| `email:search` | Search email metadata and return only the explicitly permitted preview/snippet fields |
| `email:read` | Fetch the content of an identified email |
| `contacts:search` | Search contact records |
| `contacts:read` | Fetch a contact record |
| `documents:search` | Search documents and return permitted previews/evidence |
| `documents:read` | Fetch document content |

Final scope names and the data returned by each tool must be decided together. In particular, determine whether snippets count as read access or search access. Enforce scopes in the MCP layer and again at the internal Retrieval authorization boundary; do not rely only on tool descriptions or model instructions.

## 4. End-to-end request flows

### 4.1 Connector onboarding and OAuth authorization

1. User chooses **Connect Rosalind** in an AI client and enters the Rosalind MCP endpoint.
2. MCP client discovers the MCP protected-resource metadata at the endpoint and discovers the associated authorization server through OAuth Authorization Server Metadata or OpenID Connect discovery.
3. MCP client obtains an OAuth client ID using a supported registration method: pre-registration, Client ID Metadata Documents, or Dynamic Client Registration if required for compatibility.
4. MCP client starts Authorization Code flow with PKCE S256 and the requested MCP resource indicator and scopes.
5. Rosalind authenticates the user through Keycloak and displays a Rosalind consent page that explains the client, requested data categories, and scopes.
6. On consent, Rosalind creates or activates a connector-grant record and associates it with the OAuth authorization/grant/session as appropriate.
7. Keycloak returns an authorization code; the client redeems it using its PKCE verifier and receives an access token intended for the Rosalind MCP resource. Refresh tokens are issued only according to the authorization-server policy and client capability.
8. The client calls the MCP endpoint with `Authorization: Bearer <access-token>` on every HTTP request.

Requirements:

- Implement OAuth Protected Resource Metadata (RFC 9728) for the MCP resource.
- Publish Authorization Server Metadata (RFC 8414) or OIDC Discovery metadata from Keycloak.
- Enforce exact redirect URI validation, `state`, PKCE S256, issuer validation, and resource/audience binding.
- Do not put access tokens in query strings.
- The MCP server accepts only tokens issued by the configured authorization server and intended for the MCP resource. It must not accept or relay tokens issued for unrelated APIs.
- Request least-privilege scopes. Return an insufficient-scope challenge when a tool requires a permission the connection has not granted.
- A valid OAuth login is not by itself sufficient: the connector grant must also be active.

### 4.2 MCP request authentication and authorization

For every MCP request:

1. Validate the token signature (or introspect it), issuer, expiry, not-before, audience, and allowed signing algorithm.
2. Resolve `sub` to the Rosalind account. Never derive the account from request parameters or arbitrary headers.
3. Resolve the associated `connection_id` and verify that the grant is active, belongs to that account, and matches the OAuth client/session context.
4. Check the required scope for the MCP method/tool.
5. Apply rate limits and request-size limits.
6. Generate a request/correlation ID and an authorization context.
7. Call the internal RAG API with a separate internal credential and the verified context.
8. Record the authorization decision and tool invocation in the audit trail.

Suggested verified request context:

```text
account_id
keycloak_subject
connection_id
oauth_client_id
requested_tool
granted_scopes
request_id
issued_at
```

This context must be constructed from validated token claims and server-side grant data. It must not be copied from untrusted MCP tool arguments.

### 4.3 MCP → RAG/Retrieval service authentication

The MCP access token is for the MCP resource. Do not forward it to the internal RAG or Retrieval API as a bearer token. The internal API has a different audience and trust boundary.

Preferred approach:

- Register distinct Keycloak clients for the MCP workload and the internal RAG/Retrieval API.
- Authenticate the MCP workload as a confidential client / workload identity.
- Use **Keycloak Standard Token Exchange V2** to exchange the validated MCP user token for a short-lived access token intended only for the internal RAG/Retrieval API. The subject should remain the user; the audience should be the internal target service; the token should contain only the required internal scopes.
- Configure the token-exchange permissions narrowly. The MCP workload must not be able to exchange arbitrary users' tokens or request arbitrary audiences.
- Use mTLS between internal services where practical, or another platform workload-identity mechanism, in addition to the audience-restricted token.
- Carry `connection_id`, original OAuth client identity, and granted Rosalind scopes through trusted claims or a server-signed internal request context. Verify the selected Keycloak token-exchange configuration actually preserves the claims needed for authorization and audit; do not assume the external client's `azp` survives unchanged.

If Keycloak token exchange cannot preserve the required grant context cleanly, use a small internal token/context-issuance component. It must validate the MCP token and grant first, then issue a short-lived signed assertion for the internal API. The internal API must validate the assertion's issuer, audience, expiry, signature, and service identity. Do not replace this with unsigned headers.

The internal API should accept requests only from authenticated Rosalind workloads. Network isolation alone is not authentication.

### 4.4 RAG/Retrieval → personal PostgreSQL database authentication

The Retrieval service, not the external AI client or MCP gateway, performs the database connection.

For each authorized request:

1. Validate the internal token/assertion and the caller's workload identity.
2. Resolve the verified `account_id` to an active environment through the control-plane registry.
3. Obtain only non-secret connection metadata from the registry: host, port, database name, environment status, and secret reference/version.
4. Retrieve the tenant's Retrieval credential from the secret manager using the Retrieval service's workload identity.
5. Connect over TLS with certificate and hostname verification (`sslmode=verify-full` where applicable) and PostgreSQL SCRAM-SHA-256 authentication.
6. Use the tenant-specific Retrieval login role, start a read-only transaction, enforce query/time limits, execute parameterized repository queries, and close/return the connection to that tenant's pool.

The `account_id` used for environment resolution must come from the verified internal identity context, not a model argument, MCP tool argument, URL path, or client-supplied environment ID.

## 5. PostgreSQL roles, permissions, and secrets

### 5.1 Per-tenant, per-workload database roles

Provision a distinct login role for each tenant and workload. Suggested roles:

| Role | Used by | Permissions |
|---|---|---|
| `retrieval_login` | Online Retrieval service | Read-only access to the exact source/content/indexing tables and views needed by retrieval |
| `indexing_login` | Indexing workers | Read source/content; write indexing tables |
| `content_login` | Content-processing workers | Read source; write normalized content |
| `source_login` | Source integration workers | Write source data required by sync |

The names are repeated per tenant's own database; the actual credentials must be distinct. Do not create one shared `retrieval_login` password that can access all tenant databases.

PostgreSQL roles are cluster-wide, so when several tenant databases share a PostgreSQL cluster, still provision tenant-specific roles and restrict each role's database access and object privileges. Do not grant cross-tenant database connectivity or membership in privileged roles.

### 5.2 Retrieval role permissions

- Grant `CONNECT` only to the relevant personal database.
- Grant `USAGE` only on the schemas Retrieval must read.
- Grant `SELECT` only on the required tables/views.
- Configure default privileges for future tables created by the designated schema owner.
- Do not grant `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `CREATE`, `TEMP`, role membership, ownership, or superuser privileges unless an explicit reviewed requirement exists.
- Do not grant broad `EXECUTE` on application-defined functions. Audit any functions/views that could perform writes or expose data outside the intended read model.
- Use parameterized SQL and explicit repository methods. Never expose a general-purpose SQL execution tool to the AI client.
- Set read-only transaction mode and a server-side `statement_timeout`; enforce application-level query timeouts and result limits too.

Illustrative provisioning SQL (adjust schema names and owner roles to the actual Rosalind schema):

```sql
CREATE ROLE retrieval_login LOGIN PASSWORD '<managed-secret>';

GRANT CONNECT ON DATABASE personal_db TO retrieval_login;
GRANT USAGE ON SCHEMA source, content, indexing TO retrieval_login;
GRANT SELECT ON ALL TABLES IN SCHEMA source, content, indexing
    TO retrieval_login;

-- Run as the role that creates future tables in the relevant schemas.
ALTER DEFAULT PRIVILEGES IN SCHEMA source
    GRANT SELECT ON TABLES TO retrieval_login;
ALTER DEFAULT PRIVILEGES IN SCHEMA content
    GRANT SELECT ON TABLES TO retrieval_login;
ALTER DEFAULT PRIVILEGES IN SCHEMA indexing
    GRANT SELECT ON TABLES TO retrieval_login;
```

The SQL above is illustrative, not a final migration. Default privileges are owner-specific; apply them for every role that creates objects in the relevant schemas. Verify the effective privileges in integration tests.

### 5.3 Secret storage and provisioning

Control-plane registry stores non-secret metadata only:

```text
environment_id
account_id
database_host
database_port
database_name
secret_reference
credential_version
environment_status
```

Secret manager stores the actual login credential (and certificates, if used):

```text
secret_reference: tenant/{environment_id}/retrieval
username: retrieval_login
password: <secret>
```

Implementation steps:

- Define a `DatabaseCredentialProvider` interface; do not couple Retrieval repositories to Vault-specific APIs.
- Provision the Retrieval login role when the user's database environment is created.
- Write its credential to Vault/OpenBao or the selected encrypted secret store.
- Store only the secret reference and credential version in the environment registry.
- Give the Retrieval workload identity permission to read only the tenant secret references that its resolver authorizes. Avoid a broad secret-manager policy that permits arbitrary path reads based on caller input.
- Rotate credentials through a controlled operation that updates PostgreSQL and the secret manager safely, increments the credential version, and invalidates affected connection pools.
- On environment shutdown/deletion, disable the role and revoke/delete the corresponding secret according to the account-deletion lifecycle.

**MVP choice:** static per-tenant credentials in a secret manager with rotation. Later, evaluate Vault/OpenBao PostgreSQL dynamic credentials. Do not introduce short-lived database leases until engine-pool invalidation and lease renewal/revocation are implemented and tested.

## 6. Retrieval service implementation

### 6.1 Service shape

Implement a shared, stateless FastAPI service, horizontally scalable independently of the MCP server. The MCP server is a thin adapter; the internal service exposes typed retrieval operations.

Keep the service's ports/adapters boundaries explicit:

- **Inbound ports:** internal HTTP API; authenticated request context.
- **Application services:** authorization, retrieval orchestration, limits, evidence assembly.
- **Outbound ports:** environment resolver, credential provider, personal-database session factory, email/document/contact repositories, audit sink.
- **Adapters:** Keycloak/internal-token verifier, control-plane client, Vault/OpenBao client, SQLAlchemy PostgreSQL adapter, audit writer.

Example internal API surface:

```text
POST /internal/v1/emails/search
POST /internal/v1/emails/get
POST /internal/v1/contacts/search
POST /internal/v1/contacts/get
POST /internal/v1/documents/search
POST /internal/v1/documents/get
```

All endpoints require the internal service token and verified user context. Do not accept `account_id`, `environment_id`, `database_host`, `database_name`, `username`, or `password` as trusted request-body fields. Resource IDs must be checked within the resolved user's database.

### 6.2 Retrieval behavior

- Reuse the existing retrieval/indexing design: structured filtering where appropriate, hybrid lexical + vector retrieval, reciprocal-rank fusion, optional reranking, and evidence assembly.
- Keep online retrieval synchronous and bounded. Do not route normal interactive retrieval through Temporal.
- Use the existing `LIST`/structured-search capability for deterministic filters and `RANKED` search for relevance-driven retrieval.
- Provide lexical-only fallback if embedding/query-vector generation is unavailable. If reranking fails, return the fused results rather than failing the entire request.
- Apply per-tool limits: maximum query length, top-k, date range, page size, result bytes, and per-request execution budget.
- Return evidence with stable source/resource identifiers, relevant metadata, snippet/content, and provenance needed for citations. Do not return internal DB identifiers that expose cross-tenant implementation details unless they are deliberately part of the API contract.
- Avoid caching user evidence initially. Cache only safe metadata where necessary, keyed by tenant/environment and version, with explicit invalidation.

### 6.3 MCP tool design

Expose a small set of typed, stable tools. Initial examples:

| Tool | Required scope | Purpose |
|---|---|---|
| `search_emails` | `email:search` | Search messages by query, sender, recipient, date, mailbox, and supported filters |
| `get_email` | `email:read` | Retrieve the content of a specific email identified by a Rosalind resource reference |
| `search_contacts` | `contacts:search` | Search the user's contacts |
| `get_contact` | `contacts:read` | Retrieve a specific contact |
| `search_documents` | `documents:search` | Search the user's documents |
| `get_document` | `documents:read` | Retrieve a specific document or bounded excerpt |

Tool design requirements:

- Validate arguments with Pydantic models and reject unknown or oversized fields.
- The tool schema must not expose tenant selection, arbitrary SQL, DB routing, or internal service credentials.
- Use opaque resource references. Always query within the currently resolved user's database.
- Distinguish search previews from full-content reads so consent and scope semantics remain understandable.
- Return source references and enough metadata for the calling AI client to cite evidence.
- Keep tool outputs bounded and predictable. Use pagination or a follow-up `get_*` call for full content.

## 7. Tenant-aware connection management

### 7.1 Engine cache

Use SQLAlchemy engines and bounded connection pools. Cache engines by:

```text
(environment_id, workload, credential_version)
```

Do not key only by hostname or database name. The tenant and credential version are part of the security boundary.

Required behavior:

- Create an engine lazily after environment authorization and secret resolution.
- Use small, explicit `pool_size`, `max_overflow`, `pool_timeout`, `pool_recycle`, and `pool_pre_ping` settings.
- Bound the number of resident engines with an LRU/TTL policy; dispose idle engines when evicted.
- On credential-version change, stop using the old engine, drain checked-out connections, and dispose its pool.
- Never reuse one SQLAlchemy session/connection across tenant contexts.
- Ensure request-scoped sessions are closed on success, error, timeout, and cancellation.
- Calculate the total possible connections across replicas and worker processes before choosing pool sizes. Add PgBouncer at the PostgreSQL-cluster boundary only when connection fan-out or churn warrants it.

### 7.2 Environment resolver

Define a narrow interface, for example:

```python
class UserEnvironmentResolver(Protocol):
    async def resolve(self, account_id: AccountId) -> UserDatabaseEnvironment:
        """Resolve an active environment for a verified Rosalind account."""
```

`UserDatabaseEnvironment` should expose non-secret routing metadata and a secret reference, not a plaintext password. Enforce:

- Account exists and is active.
- Environment belongs to the account.
- Environment state permits retrieval (`ready`, not `suspended`, `deleting`, or `deleted`).
- Database endpoint is from trusted provisioning metadata, never arbitrary caller input.
- Secret reference is derived by the resolver, not assembled from user-supplied strings.

The resolver may cache non-secret environment metadata briefly. Authorization and connector-grant status must be checked per request or through a revocation design with a documented, bounded propagation delay.

## 8. Authorization, revocation, and audit

### 8.1 Authorization enforcement

Enforce authorization at two layers:

1. MCP layer: validate the OAuth token, active connector grant, and tool scope.
2. RAG/Retrieval layer: independently validate the internal token, user/account, connection ID, scope, and resource-level policy before accessing the database.

The second layer prevents an internal API caller from bypassing the connector boundary. The owner user's broad account access must not implicitly grant every future agent capability; keep agent/connection scopes explicit so finer-grained policies can be added later.

### 8.2 Revocation semantics

When the user disconnects a connector:

- Mark the connector grant revoked and record `revoked_at`/reason.
- Revoke the corresponding Keycloak authorization grant/refresh-token session using the supported Keycloak lifecycle API.
- Reject all future MCP requests associated with that `connection_id`.
- Ensure in-flight operations are bounded and cancelable where feasible.
- Use short-lived access tokens and an active-grant check (or a deliberately bounded grant-status cache) to control the revocation window.
- Do **not** rotate the database password merely because one connector was disconnected. Database credentials belong to Rosalind workloads, not to the AI client.

Account deletion or environment destruction is a separate lifecycle: revoke all connector grants, disable the environment, revoke database credentials, and execute the established data-deletion policy.

### 8.3 Audit model

The user should be able to understand which agent accessed which data. Record at least:

```text
request_id
timestamp
account_id
connection_id
oauth_client_id
workload_identity
tool_name
required_scope
authorization_decision
query_category / normalized filter summary
returned_resource_ids and versions
returned_evidence/chunk identifiers
result_count
latency
failure_category
```

Do not put email bodies, document contents, access tokens, refresh tokens, DB passwords, or full connection strings in application logs or traces. For a durable disclosure audit, record stable resource IDs, versions, chunk/evidence IDs, and optionally content hashes. Do not duplicate raw personal content in the audit log by default.

## 9. Implementation phases

The phases are ordered to establish database isolation and internal contracts before exposing the connector publicly.

### Phase 0 — Architecture and security decisions

- [ ] Create ADRs for the remote MCP transport, OAuth resource identity, Keycloak clients, connector-grant model, internal token exchange, and per-tenant DB credentials.
- [ ] Confirm whether the RAG orchestration API and Retrieval API are separate deployables for the MVP. Keep the logical boundary even if they initially run in one process.
- [ ] Finalize the scope matrix and define which fields each search tool may return.
- [ ] Decide the supported MCP client registration mechanisms: pre-registration first; Client ID Metadata Documents where supported; Dynamic Client Registration only as a compatibility fallback.
- [ ] Define the internal token claims and verify that Keycloak Standard Token Exchange V2 can preserve the required user, connection, client, and scope context. Document a signed-context fallback if not.
- [ ] Decide the initial secret manager (Vault/OpenBao or existing encrypted secret store) and credential rotation policy.
- [ ] Threat-model cross-tenant access, token substitution, grant revocation, secret exfiltration, and compromised shared workers.

**Deliverable:** approved ADRs, threat model, tool/scope matrix, and API contracts.

### Phase 1 — Personal database Retrieval role provisioning

- [ ] Add a provisioning migration/operation to create a dedicated `retrieval_login` for every personal database.
- [ ] Apply database-level and schema/table-level grants using least privilege.
- [ ] Configure default privileges for future tables created by the relevant schema owners.
- [ ] Set server-side read-only defaults or enforce read-only transaction mode in the Retrieval session factory.
- [ ] Configure PostgreSQL SCRAM-SHA-256 password authentication and TLS; require server certificate/hostname verification from Retrieval.
- [ ] Add tests proving that Retrieval can read required objects but cannot write, create objects, administer roles, or connect to another tenant database.
- [ ] Ensure source/content/indexing schema changes update Retrieval grants explicitly.

**Deliverable:** reproducible per-tenant DB role provisioning and privilege tests.

### Phase 2 — Environment resolver and secrets integration

- [ ] Define `UserEnvironmentResolver` and `DatabaseCredentialProvider` ports.
- [ ] Extend the control-plane registry with environment routing metadata, secret reference, credential version, and environment lifecycle status.
- [ ] Implement the resolver using verified `account_id` only.
- [ ] Provision and store Retrieval credentials in the selected secret manager.
- [ ] Implement workload identity for Retrieval to access the secret manager.
- [ ] Ensure secret-manager policies are scoped to the Retrieval workload and authorized tenant secret references.
- [ ] Implement credential rotation and credential-version changes.
- [ ] Add tests for inactive accounts, wrong-account environment references, missing secrets, secret access denial, and environment deletion.

**Deliverable:** Retrieval can safely resolve and connect to a test user's database without receiving database credentials from an API caller.

### Phase 3 — Tenant-aware SQLAlchemy session factory

- [ ] Implement the engine registry keyed by `(environment_id, workload, credential_version)`.
- [ ] Add bounded cache eviction, engine disposal, pool sizing, pre-ping, timeouts, and metrics.
- [ ] Implement request-scoped session/connection lifetimes with guaranteed cleanup.
- [ ] Ensure no connection/session can be handed from one tenant context to another.
- [ ] Add explicit read-only transaction behavior and PostgreSQL statement timeout.
- [ ] Test credential rotation while requests are active and verify old pools are drained/disposed safely.
- [ ] Calculate connection budgets across the number of Retrieval replicas and database instances. Add PgBouncer only if the resulting fan-out requires it.

**Deliverable:** safe, bounded per-tenant connection management.

### Phase 4 — Retrieval API and evidence contracts

- [ ] Implement authenticated internal API routes for email, contact, and document search/fetch.
- [ ] Implement the application-layer authorization context and require it in every use case.
- [ ] Implement repositories against the user's personal DB through the session factory.
- [ ] Integrate structured search and existing hybrid retrieval (lexical + pgvector + RRF; optional reranking).
- [ ] Add lexical fallback and reranker-failure fallback.
- [ ] Return bounded evidence with stable source references, source metadata, and provenance.
- [ ] Add query limits, result limits, timeouts, and cancellation handling.
- [ ] Ensure arbitrary SQL and tenant/environment selection are not exposed through the API.
- [ ] Implement audit events for allow/deny decisions and returned evidence identifiers.

**Deliverable:** internal Retrieval API that can serve one tenant's data using only that tenant's Retrieval role.

### Phase 5 — Internal RAG/Retrieval authentication

- [ ] Register Keycloak clients for the MCP workload and internal RAG/Retrieval API.
- [ ] Configure the MCP workload as a confidential client/workload identity.
- [ ] Configure Standard Token Exchange V2 to exchange an MCP-audience user token for a short-lived token targeted at the internal API.
- [ ] Confirm the exchanged token has the expected subject, target audience, reduced scope, expiry, and connection context.
- [ ] Configure mTLS or the selected workload identity between MCP, RAG, and Retrieval services.
- [ ] Implement internal token validation (signature/JWKS or introspection, issuer, audience, expiry, allowed scopes, workload identity).
- [ ] Reject external MCP tokens at internal APIs; reject service tokens at the public MCP endpoint.
- [ ] Test wrong audience, wrong issuer, wrong workload, expired token, invalid signature, and over-scoped token.

**Deliverable:** authenticated service-to-service call carrying verifiable, least-privilege user context.

### Phase 6 — MCP endpoint and connector OAuth

- [ ] Implement the remote MCP server over Streamable HTTP.
- [ ] Implement OAuth Protected Resource Metadata (RFC 9728) and the configured authorization-server discovery path.
- [ ] Configure Keycloak Authorization Server Metadata or OIDC Discovery.
- [ ] Configure client registration (pre-registered clients, supported client ID metadata documents, and any required compatibility fallback).
- [ ] Implement Authorization Code + PKCE S256, resource indicator, state, exact redirect URI validation, and issuer validation.
- [ ] Build the Rosalind consent experience and persist the connector grant, granted scopes, OAuth client ID, and `connection_id`.
- [ ] Implement MCP bearer-token verification and active-grant lookup on every request.
- [ ] Implement scope challenges and predictable `401`/`403` behavior.
- [ ] Do not trust client-info metadata or headers for authentication.
- [ ] Test at least one supported remote MCP client end-to-end before expanding the compatibility matrix.

**Deliverable:** a user can connect an AI client to Rosalind and authorize a scoped connector grant.

### Phase 7 — MCP tools and end-to-end vertical slice

- [ ] Implement `search_emails` and `get_email` first.
- [ ] Map tool scopes to Retrieval permissions and validate both layers.
- [ ] Pass only validated user context to the internal API.
- [ ] Ensure full-content reads require the stronger read scope.
- [ ] Return source references and citation-friendly evidence.
- [ ] Add contacts and documents after the email vertical slice is stable.
- [ ] Verify that the agent sees only data from the authenticated user's personal database.

**Deliverable:** one complete user journey from connector setup to authorized email retrieval, then expansion to other data domains.

### Phase 8 — Revocation, audit, operations, and hardening

- [ ] Implement connector disconnect/revoke UI and backend lifecycle.
- [ ] Revoke Keycloak authorization/refresh-token state and mark the grant revoked.
- [ ] Enforce the documented access-token revocation window.
- [ ] Implement audit querying/export for users and operators, with content-free records by default.
- [ ] Add rate limits by account, connection, client, and tool.
- [ ] Add metrics for authorization failures, grant checks, resolver latency, secret fetches, engine cache hits/evictions, pool saturation, DB latency, timeouts, and returned evidence counts.
- [ ] Redact tokens, secrets, message bodies, and document content from logs and traces.
- [ ] Add runbooks for secret-manager outage, database unavailable, credential rotation failure, environment suspension, connector compromise, and account deletion.
- [ ] Run load and adversarial tenant-isolation tests before production rollout.

**Deliverable:** operable and auditable production connector/retrieval path.

## 10. Testing strategy and acceptance criteria

### 10.1 OAuth and connector tests

- [ ] Authorization Code + PKCE succeeds for a supported public MCP client.
- [ ] Invalid state, invalid issuer, redirect URI mismatch, invalid PKCE verifier, wrong resource, wrong audience, bad signature, expired token, and revoked grant are rejected.
- [ ] A token issued for another Rosalind API is rejected by the MCP server.
- [ ] A token issued for MCP is not accepted by the internal Retrieval API.
- [ ] An inactive or revoked `connection_id` is denied even if an access token has not yet expired.
- [ ] Missing `email:read` denies `get_email` even when `email:search` is granted.
- [ ] Spoofed `X-AI-Tool`, user-agent, MCP client-info, `account_id`, or `environment_id` does not change authorization or routing.
- [ ] OAuth client identity is not mistaken for a unique installation identity.

### 10.2 Service-to-service tests

- [ ] Only the MCP workload can call the internal RAG API using the approved workload identity.
- [ ] The internal API validates issuer, signature, audience, expiry, and required scope.
- [ ] A token for the wrong service audience is rejected.
- [ ] The user subject and connection/grant context survive token exchange or the signed-context fallback.
- [ ] The internal service does not accept a user-supplied account or environment override.

### 10.3 Database isolation tests

Create at least two test users, A and B, with distinct personal databases and credentials.

- [ ] A valid request for A reads only A's database.
- [ ] A request authenticated as A cannot retrieve B's environment, secret reference, or records by changing request arguments.
- [ ] A resource ID belonging to B does not resolve in A's database.
- [ ] The Retrieval database role can `SELECT` permitted data but cannot `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `CREATE`, alter roles, or connect to B's database.
- [ ] Indexing and content-processing credentials cannot be obtained through the Retrieval credential provider.
- [ ] A database outage or missing secret fails closed; the service does not fall back to a shared/global credential.
- [ ] Concurrent A/B requests never share a SQLAlchemy session or connection.
- [ ] Credential rotation invalidates old engine pools and new connections use the new credential.

### 10.4 Retrieval and evidence tests

- [ ] Structured `LIST` queries enforce the same tenant and scope checks as ranked search.
- [ ] Hybrid retrieval returns deterministic, provenance-bearing evidence within configured limits.
- [ ] Lexical fallback works when embedding is unavailable; reranker fallback works when reranking fails.
- [ ] Full-content access requires the relevant read scope.
- [ ] Audit events record all returned resource/evidence identifiers without writing raw content or credentials to logs.
- [ ] Timeouts, cancellation, oversized queries, excessive top-k values, and oversized documents are handled safely.

### 10.5 Release acceptance criteria

The first production release is ready when:

1. A user can connect at least one supported remote MCP client through OAuth Authorization Code + PKCE.
2. Each MCP request is tied to a verified user, OAuth client, and active connector grant.
3. The internal RAG/Retrieval API accepts only authenticated Rosalind workloads and audience-specific internal tokens.
4. Retrieval resolves the user's environment server-side and authenticates to that database with a tenant-specific, read-only PostgreSQL role.
5. Automated tests demonstrate cross-tenant isolation, revoked-grant denial, and database write denial.
6. Evidence returned to an agent is auditable by connection, tool, source resource, and evidence identifier.
7. No database credential, refresh token, raw personal content, or arbitrary tenant-routing control is exposed to the external AI client.

## 11. Operational and security invariants

Treat these as code-review and release-blocking invariants:

1. **Tenant identity comes from a verified token.** Never from tool arguments, headers, query parameters, or client metadata.
2. **The MCP access token is only for the MCP resource.** Never forward it to internal APIs or accept it as a database credential.
3. **Internal calls use workload authentication plus an internal, audience-restricted user-context token/assertion.**
4. **Only Retrieval connects to personal databases for online retrieval.** MCP clients and the public MCP server have no database credentials.
5. **Every tenant has a distinct Retrieval database login.** No global Retrieval DB account with access to all personal databases.
6. **Database permissions are read-only and minimal.** Application checks are not a substitute for PostgreSQL grants.
7. **Environment and secret resolution is server-side.** Registry metadata and credentials are never supplied by the AI client.
8. **Connector revocation is independent of database credential rotation.** Disconnecting one connector must not break other authorized Rosalind workloads.
9. **No personal content or secrets in operational logs.** Audit evidence identifiers and access decisions instead.
10. **Fail closed.** Missing identity, grant, environment, secret, DB connection, or policy decision means no data is returned.

## 12. Explicit non-goals for the MVP

- Deploying one MCP, RAG, or Retrieval service per user.
- Giving AI clients direct database connectivity or database credentials.
- Exposing arbitrary SQL or unrestricted database tools through MCP.
- Introducing Kafka or a separate event broker for synchronous Retrieval.
- Introducing Kubernetes solely to implement the connector or Retrieval path; the existing container-based deployment approach is sufficient initially.
- Implementing every AI client integration before one remote MCP client has passed the full end-to-end security test suite.
- Dynamic database credentials on day one. Keep the secret-provider abstraction so this can be added after static credential rotation is reliable.

## 13. Primary references

Protocol and identity:

- [Model Context Protocol — Authorization (2026-07-28 specification)](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2026-07-28/basic/authorization/index.mdx) — protected-resource metadata, authorization-server discovery, client registration, token audience validation, PKCE flow, and token-handling requirements.
- [RFC 9728 — OAuth 2.0 Protected Resource Metadata](https://www.rfc-editor.org/rfc/rfc9728.html).
- [RFC 8414 — OAuth 2.0 Authorization Server Metadata](https://www.rfc-editor.org/rfc/rfc8414.html).
- [Keycloak — Configuring and using token exchange](https://www.keycloak.org/securing-apps/token-exchange) — use Standard Token Exchange V2; avoid the deprecated legacy V1 flow.

Database authentication and connection management:

- [PostgreSQL 18 — Password Authentication](https://www.postgresql.org/docs/18/auth-password.html) — SCRAM-SHA-256.
- [PostgreSQL — libpq connection parameters](https://www.postgresql.org/docs/current/libpq-connect.html) — TLS modes including `verify-full` and channel binding options.
- [SQLAlchemy 2.0 — Working with Engines and Connections](https://docs.sqlalchemy.org/en/20/core/connections.html) — engine lifecycle, pooling, and disposal.
- [HashiCorp Vault — PostgreSQL database secrets engine](https://developer.hashicorp.com/vault/docs/secrets/databases/postgresql) — static and dynamic PostgreSQL credential support.

---

## 14. Suggested implementation order for the first vertical slice

To keep the initial delivery focused, implement the following exact path before adding more tools:

1. Provision two isolated personal PostgreSQL databases with separate Retrieval logins and secret references.
2. Implement account-to-environment resolution and the tenant-aware SQLAlchemy session factory.
3. Implement `search_emails` and `get_email` in the internal Retrieval API, with read-only DB enforcement and audit events.
4. Configure Keycloak MCP resource tokens and the MCP-to-Retrieval internal token exchange.
5. Implement the remote MCP endpoint, OAuth Protected Resource Metadata, Authorization Code + PKCE, and connector-grant persistence.
6. Connect one real MCP client and complete the OAuth → MCP tool → internal Retrieval API → tenant database flow.
7. Run the A/B cross-tenant, revoked-grant, wrong-audience, and DB write-denial tests.
8. Only after these tests pass, add contacts, documents, additional clients, and richer audit UX.

This vertical slice validates the most important architectural property early: the agent can only reach the personal database belonging to the authenticated Rosalind user, and only through an explicitly authorized connector grant.
