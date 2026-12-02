# Rosalind — Unified Identity and Authentication Implementation Plan

**Status:** Proposed implementation plan  
**Scope:** Centralized human authentication, application SSO, service identity, account mapping and per-user environment resolution  
**Identity provider:** Keycloak (first supported OIDC provider)  
**Protocols:** OpenID Connect (OIDC), OAuth 2.0, JWT access tokens  
**Initial deployment:** Local Docker Compose; designed for Rosalind-managed, user-controlled-cloud and self-hosted deployments

---

## 1. Objective

Establish a unified authentication architecture across Rosalind and the email stack using Keycloak as the initial Identity Provider (IdP).

The system should give users one identity and sign-in experience across Rosalind applications and, where the integration is validated, Roundcube and Stalwart. It should also provide distinct machine identities for background workers and internal services.

Keycloak is responsible for authenticating principals and issuing tokens. Rosalind remains responsible for its internal account model, mapping authenticated identities to personal data environments, and enforcing application access rules.

The implementation must preserve the existing architectural separation:

- **Control plane:** Rosalind accounts, external identity mappings, environment registry, deployment configuration and service discovery.
- **Personal data plane:** each user's independent PostgreSQL database, object storage and derived data.
- **Compute plane:** APIs, connectors, processing workers, indexing workers, Temporal workers and model runtimes.
- **Identity plane:** Keycloak and the OIDC configuration used by clients and resource servers. This is a shared platform capability, not a replacement for the control plane or data plane.

### 1.1 Desired outcome

A user authenticates through Keycloak. Rosalind APIs validate the resulting access token, resolve the external identity to an internal Rosalind account, resolve an authorised environment, and execute the request against that user's data environment.

Background services authenticate independently using their own service identities. They never reuse a human's browser token or share one generic service credential across all workloads.

Stalwart should accept Keycloak-issued access tokens through its external OIDC directory integration. Roundcube should use Keycloak OAuth2 where compatible with the existing dynamic per-profile mail routing; that compatibility must be proven before removing the current login path.

---

## 2. Architectural decisions

| Concern | Decision |
|---|---|
| Identity Provider | Keycloak initially |
| Identity protocol | OpenID Connect over OAuth 2.0 |
| Human identity key | `(issuer, subject)` (`iss`, `sub`) |
| Internal account identity | Rosalind-generated immutable `account_id` |
| Environment ownership | Control-plane `accounts` → `environments` relationship |
| API authentication | Validate Keycloak access tokens as resource servers |
| Web authentication | Authorization Code flow with PKCE |
| CLI authentication | Device Authorization Grant where supported, otherwise Authorization Code with PKCE |
| MCP authentication | OAuth 2.0 / OIDC flow supported by the MCP client; validate audience and scopes at the API |
| Service-to-service authentication | OAuth 2.0 Client Credentials, separate client per workload |
| Service client authentication | Private-key JWT or another supported asymmetric client-authentication method in production; client secret only for local development if needed |
| Stalwart authentication | External OIDC directory accepting Keycloak access tokens |
| Roundcube authentication | Generic OAuth2 provider, subject to integration test with existing host routing |
| Database authentication | Dedicated PostgreSQL roles and credentials; not Keycloak bearer tokens |
| Object storage authentication | S3-compatible credentials or scoped short-lived credentials; not direct human OIDC tokens by default |
| Temporal authentication | TLS/mTLS and the configured Temporal service-authentication model; not assumed to use Keycloak automatically |
| Account authorization | Rosalind control plane and application checks |
| Advanced semantic AuthZ engine | Explicitly deferred; keep integration boundaries ready |
| Provider portability | OIDC issuer and client configuration must be configurable; Keycloak is the first supported provider |

### 2.1 Authentication is not authorization

Keycloak establishes who or what authenticated and issues a token for a particular client/resource. It does not decide which personal data a user or agent may retrieve from Rosalind.

For this implementation:

- Keycloak handles human authentication and machine-client authentication.
- The control plane maps external identities to Rosalind accounts and environments.
- APIs enforce account status, environment ownership and basic application permissions.
- The future policy engine will handle fine-grained resource policies, agent-scoped restrictions, sensitive-topic policies and inference/disclosure controls.

Do not encode the future semantic privacy policy engine in Keycloak roles or Haystack filters.

### 2.2 One identity provider does not mean one token for everything

Use distinct clients, audiences, scopes and tokens for distinct applications and services. A token issued for the RAG API must not automatically be accepted by Stalwart, the control-plane API or another service.

Do not forward a browser access token to background workers or store it in Temporal workflow history.

---

## 3. High-level architecture

```mermaid
flowchart TB
    USER[Human user]
    KC[Keycloak / OIDC Provider]

    subgraph CLIENTS[User-facing clients]
        WEB[Rosalind Web]
        CLI[Rosalind CLI]
        MCP[MCP client]
        RC[Roundcube]
    end

    subgraph CONTROL[Rosalind control plane]
        CPAPI[Control-plane API]
        IDMAP[Accounts and identity mapping]
        ENV[Environment registry]
        CPAPI --> IDMAP
        IDMAP --> ENV
    end

    subgraph COMPUTE[Rosalind compute plane]
        RAG[RAG / Retrieval API]
        SI[Source Integration]
        CONTENT[Content Processing]
        INDEX[Indexing]
        MIG[Migration worker]
        TEMP[Temporal]
    end

    subgraph MAIL[Email infrastructure]
        ST[Stalwart instances]
    end

    USER --> KC
    KC --> WEB
    KC --> CLI
    KC --> MCP
    KC --> RC

    WEB --> RAG
    CLI --> RAG
    MCP --> RAG
    RAG --> CPAPI
    CPAPI --> ENV

    SI --> ST
    RC --> ST
    KC -. OIDC access tokens .-> ST

    TEMP --> SI
    TEMP --> CONTENT
    TEMP --> INDEX
    TEMP --> MIG

    KC -. service identities .-> COMPUTE
```

The diagram describes logical trust relationships. Some calls may be local module calls in the initial deployment; the same identity contracts should be retained when components are deployed separately.

---

## 4. Keycloak deployment and realm organisation

### 4.1 Deployment model

Deploy Keycloak as an identity service in the control-plane/platform layer.

For local development, run a dedicated Keycloak instance through Docker Compose with a reproducible realm/client configuration. Production should use a supported Keycloak deployment with persistent storage, backups, TLS, monitoring and a documented upgrade process.

Do not create one realm per Rosalind user. Realms are identity/security domains, not substitutes for the per-user data environment.

A reasonable initial model is:

- Separate realms for development, test and production environments.
- One Rosalind customer realm per Rosalind-managed deployment unless a later isolation/compliance requirement justifies a different structure.
- For self-hosted or user-controlled deployments, allow a separately configured Keycloak instance or another supported OIDC issuer.
- Support multiple trusted issuers through configuration and the identity-mapping table, not hardcoded assumptions about one global issuer.

### 4.2 Realm configuration

Configure and version-control the non-secret realm configuration:

- Realm name and issuer URL.
- Login, registration and account-recovery settings.
- Password and passkey policies as appropriate.
- MFA policy for privileged and cloud-facing accounts.
- Access-token and refresh-token lifetimes.
- Session idle and maximum lifetimes.
- Signing keys and rotation procedure.
- Required client scopes and audience mappers.
- Client definitions and redirect URI allowlists.
- Coarse-grained roles for platform operations, if needed.

Do not commit production client secrets, signing private keys or bootstrap administrator credentials to source control. Use secret injection and a rotation procedure.

### 4.3 OIDC discovery

Applications should be configured with a trusted issuer URL and use its OIDC discovery document to obtain authorization, token, JWKS and other endpoint locations.

Do not accept an arbitrary `iss` value from an incoming token and dynamically fetch its discovery document. The issuer must match a configured trusted provider. This prevents untrusted-token-driven outbound requests and issuer-confusion problems.

---

## 5. Keycloak clients

Register separate clients for user-facing applications, APIs/resource servers and background services.

Suggested initial inventory:

| Client ID | Type | Purpose | Authentication |
|---|---|---|---|
| `rosalind-web` | Public | Browser application | Authorization Code + PKCE |
| `rosalind-cli` | Public | CLI login | Device Authorization or Authorization Code + PKCE |
| `rosalind-mcp` | Client appropriate to MCP host flow | MCP access to Rosalind APIs | OAuth2/OIDC flow supported by MCP client |
| `rosalind-rag-api` | Resource server/API audience configuration | Accept tokens intended for RAG API | Token validation, not a user login client |
| `rosalind-control-api` | Resource server/API audience configuration | Accept tokens intended for control-plane API | Token validation |
| `roundcube-webmail` | Confidential | Roundcube OAuth2 login | Client secret or stronger supported client authentication |
| `rosalind-source-worker` | Confidential service client | Source integration background work | Client Credentials |
| `rosalind-content-worker` | Confidential service client | Content extraction background work | Client Credentials |
| `rosalind-indexing-worker` | Confidential service client | Chunking and indexing background work | Client Credentials |
| `rosalind-migration-worker` | Confidential service client | Database migration operations | Client Credentials |
| `rosalind-control-service` | Confidential service client | Trusted internal account/environment resolution | Client Credentials |

The list is a starting point. Do not create a client for every Python module. Create clients for independently authenticated workloads and trust boundaries.

### 5.1 Audience design

Define explicit audiences for each protected API, for example:

- `rosalind-rag-api`
- `rosalind-control-api`
- `stalwart-mail`

A token should be accepted only by the intended resource server. Configure Keycloak audience mappers/client scopes so the appropriate audience appears in the access token.

The API must reject tokens with a missing or incorrect audience. Do not disable audience validation to make integration easier.

### 5.2 Scopes and roles

Use scopes for coarse-grained API capabilities and client/service roles for platform-level privileges where appropriate.

Examples may include:

- `rag:query`
- `environment:read`
- `source:sync`
- `content:process`
- `index:write`
- `database:migrate`

These names are illustrative contracts, not a complete permission model. Define the actual scopes centrally and document which API accepts each one.

Do not use Keycloak roles as a substitute for resource-level authorization or future sensitive-information policies.

---

## 6. Rosalind control-plane identity model

Keycloak authenticates a principal. Rosalind needs a stable internal account record to own environments, subscriptions, settings and future policies.

### 6.1 Recommended tables

The following tables belong in the **control-plane database**, not in each user's personal data database.

```sql
CREATE TABLE control.accounts (
    id UUID PRIMARY KEY,
    status TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE control.account_identities (
    id UUID PRIMARY KEY,
    account_id UUID NOT NULL REFERENCES control.accounts(id),
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (issuer, subject)
);

CREATE INDEX ix_account_identities_account_id
    ON control.account_identities(account_id);
```

The exact schema should follow the existing control-plane naming and migration conventions. The important constraint is uniqueness of `(issuer, subject)`.

### 6.2 Identity mapping rules

- Use `iss` and `sub` from a validated access token as the external identity key.
- Generate an internal immutable Rosalind `account_id`.
- Never use email address as the primary identity key; email can change and is not a stable OIDC subject identifier.
- Support multiple external identities mapping to one internal account only through an explicit, authenticated account-linking flow.
- Never automatically merge accounts just because two IdPs issue the same email address.
- If an identity provider or realm is migrated, treat issuer/subject migration as an explicit account-linking/migration operation.
- Store email/display-name claims as profile attributes only if needed; track verification status and update rules separately.

### 6.3 Environment ownership

The control-plane environment registry should relate environments to internal accounts:

```text
control.accounts
    1
    |
    +---- N control.environments
              ├── environment_id
              ├── account_id
              ├── deployment_type
              ├── database_cluster_id
              ├── database_name
              ├── storage_config_ref
              └── status
```

The existing environment model may currently contain `user_id`; migrate deliberately to `account_id` or maintain a compatibility mapping during the transition. Do not duplicate ownership logic in the RAG API.

If an account has one active personal environment, resolve it deterministically. If accounts can have multiple environments, require an environment selector in the request only as a *requested target*, then verify that the authenticated account owns or is permitted to use it. Never trust a client-supplied `environment_id` without that ownership check.

### 6.4 Environment resolver contract

Create a shared application service in the control plane:

```python
class EnvironmentResolver(Protocol):
    async def resolve_for_account(
        self,
        account_id: UUID,
        requested_environment_id: UUID | None = None,
    ) -> ResolvedEnvironment: ...
```

The result should contain an internal environment ID, deployment/location metadata and references to secrets/configuration. It should not return a database password to a browser or general API response.

For services that need direct database access, use a narrowly scoped server-side connection resolver that obtains credentials from the secrets manager. Do not expose raw connection strings to end users or unrelated application modules.

---

## 7. API access-token validation

All Rosalind APIs that accept user tokens must use a shared, tested OIDC validation package or shared identity module. Do not implement JWT verification independently in every service.

### 7.1 Validation requirements

For every bearer access token:

1. Require the `Authorization: Bearer` scheme over TLS.
2. Verify the signature using keys from the configured issuer's JWKS endpoint.
3. Support only explicitly allowed asymmetric signing algorithms. Do not accept `alg=none` or choose algorithms based solely on token input.
4. Validate exact issuer (`iss`).
5. Validate the target API audience (`aud`).
6. Validate expiration (`exp`) and not-before (`nbf`) where present; apply only a small documented clock-skew allowance.
7. Validate token type/claims sufficiently to reject ID tokens and refresh tokens as API credentials.
8. Validate required client identity (`azp` or the applicable client claim) when the API has a client allowlist.
9. Validate required scopes/roles for the endpoint.
10. Resolve `(iss, sub)` to an active Rosalind account.
11. Reject suspended, deleted or otherwise inactive accounts.
12. Resolve and verify the target environment before accessing user data.

JWKS caching and key-rotation handling should be provided by a maintained OIDC/JWT library. Refresh the key set when an unknown `kid` is encountered, with rate limits and safe failure behaviour.

### 7.2 Access token versus ID token

APIs must accept access tokens intended for that API. ID tokens are issued to the OIDC client to communicate authentication information and must not be treated as general API bearer tokens.

Do not use an ID token, refresh token or browser session cookie as a substitute for a properly audience-restricted API access token.

### 7.3 Account status and revocation

JWT verification alone does not guarantee immediate revocation of an already-issued token. Define:

- Short, appropriate access-token lifetimes.
- Refresh-token/session revocation when an account is disabled or a session is terminated.
- An account-status check on authenticated API requests, or a bounded cache with a documented revocation delay.
- Optional token introspection for operations requiring stronger online revocation checks, where appropriate.
- A fail-closed policy when account or environment status cannot be determined for sensitive operations.

Document the effective maximum period during which a previously issued token can remain usable after account suspension.

---

## 8. User-facing client flows

### 8.1 Rosalind Web UI

Use Authorization Code with PKCE.

- Register exact redirect URIs and allowed web origins.
- Use `state` and `nonce` protections as required by the OIDC client library.
- Prefer a Backend-for-Frontend (BFF) with server-side token handling and secure, HttpOnly, SameSite cookies if the web architecture supports it.
- If the browser is a direct public OAuth client, use a maintained OIDC library and avoid storing long-lived tokens in local storage.
- Do not put client secrets in browser code.

### 8.2 CLI

Prefer Device Authorization for a terminal/device flow where supported and enabled. Otherwise use Authorization Code with PKCE and a loopback redirect.

- Store refresh tokens in the operating system's secure credential store where available.
- Do not write tokens to shell history, logs or plaintext configuration.
- Provide logout/token deletion and a clear reauthentication path.

### 8.3 MCP clients

Use the OAuth/OIDC flow supported by the MCP client and host. The MCP-facing server must validate access tokens as a resource server and enforce its own audience and scopes.

Do not treat the agent's name or a user-supplied header as an authenticated identity. The calling principal must be established from validated credentials.

### 8.4 Roundcube

Register Roundcube as a confidential OAuth2 client, with an exact redirect URI and a secret stored outside source control. Configure the generic OAuth2 provider with Keycloak's authorization, token and user-identity endpoints, the required scopes, and the expected username/email claim.

Roundcube's documented OAuth2 integration has specific prerequisites:

- The provider must support the token-endpoint client authentication method expected by the installed Roundcube version (the current generic configuration documentation specifies `client_secret_post`).
- Both IMAP and SMTP servers must support XOAUTH2.
- The callback URL must exactly match the registered redirect URI.
- The connected mailbox identity (email/username) must be available to Roundcube.

**Important routing caveat:** the current Rosalind mail architecture uses one Roundcube login page and `virtuser_query` to map a login to a per-profile Stalwart host. Roundcube's OAuth2 documentation instructs deployments to configure fixed IMAP and SMTP hosts. Do not assume that generic OAuth2 and the existing dynamic host-routing plugin work together.

Before replacing the current login path, implement a proof of concept that verifies:

1. Keycloak login and callback work.
2. Roundcube obtains and refreshes the expected tokens.
3. The mailbox identity maps to the correct Rosalind profile.
4. `virtuser_query` or an alternative routing mechanism selects the correct Stalwart instance.
5. IMAP XOAUTH2 authenticates to that instance.
6. SMTP XOAUTH2 authenticates if submission is in scope.
7. Logout, token expiry and account suspension behave correctly.

If the fixed-host limitation prevents dynamic routing, evaluate a stable IMAP/SMTP gateway that routes to the correct backend, or separate Roundcube instances per profile. Until one approach is proven, retain the current login flow as a compatibility path and do not claim complete Roundcube SSO.

---

## 9. Stalwart OIDC integration

Stalwart supports an external OpenID Connect directory. In this model Keycloak authenticates the user and issues tokens; Stalwart acts as a resource server that validates access tokens and maps the authenticated identity to a pre-provisioned mail account.

### 9.1 Target flow

```text
User / mail client
      |
      v
Keycloak login / token endpoint
      |
      v
Keycloak access token
      |
      v
JMAP / IMAP / SMTP client
      |
      v
Stalwart external OIDC directory
      |
      +-- validate signature and issuer
      +-- validate access-token form
      +-- validate audience
      +-- validate scopes
      +-- map identity claim to mailbox
      |
      v
Stalwart mailbox access
```

### 9.2 Configuration requirements

Configure the Stalwart OIDC directory using the current Stalwart documentation and validate the exact configuration against the deployed Stalwart version.

- Configure the trusted issuer and discovery/JWKS endpoints.
- Use an asymmetric signing algorithm supported by Stalwart; do not use HMAC-signed access tokens for this integration.
- Configure an identity claim such as `email` or a dedicated mailbox username claim. Prefer a stable, explicitly provisioned mailbox identifier rather than relying on mutable display attributes.
- Configure accepted audiences for Stalwart's mail resource identifier.
- Configure the required mail scopes and ensure Keycloak actually emits them in the access token.
- Require a valid access token; do not accept ID tokens or refresh tokens as mailbox credentials.
- Keep Stalwart account/mailbox provisioning separate from authentication.

### 9.3 Mailbox provisioning is separate

OIDC authentication does not automatically create a mailbox or configure its storage. Continue to provision Stalwart domains, accounts, per-profile instances, storage and routing through the existing idempotent provisioning process (currently `stalwart-cli` and profile configuration).

The Keycloak identity claim must map deterministically to the already-provisioned Stalwart account. Account creation, suspension, mailbox deletion and data-retention operations remain explicit lifecycle actions.

### 9.4 Source Integration connector credentials

Do not automatically reuse a browser token for background JMAP synchronization.

Define a separate connector credential model. For the first Stalwart connector, choose and document one of:

- A delegated user token with only the required mail scopes and a supported refresh/revocation lifecycle; or
- A dedicated per-source integration credential stored in the secret manager, with the narrowest permissions Stalwart can enforce.

The connector must be read-only at the application contract and, where supported, at the source permission/scope level. Test that write operations are denied, not merely omitted by the connector code.

The connector's source credential is distinct from the worker's identity token. The worker uses its service identity to call Rosalind/control-plane APIs and uses the source credential only to access the connected source.

---

## 10. Service-to-service authentication

Every independently deployed background workload should have its own Keycloak service client where it crosses an authenticated API boundary.

Suggested service clients:

- `rosalind-source-worker`
- `rosalind-content-worker`
- `rosalind-indexing-worker`
- `rosalind-migration-worker`
- `rosalind-control-service`

### 10.1 Client Credentials

Use OAuth 2.0 Client Credentials for machine-to-machine authentication. Configure each service account with only the roles/scopes needed for its APIs.

Production preference:

- Private-key JWT or another supported asymmetric client authentication method, with managed key rotation.
- Client secrets may be used for local development, stored in environment-specific secrets and never committed.
- Do not use one client ID/secret shared by all worker types.
- Rotate and revoke credentials with a documented operational procedure.

### 10.2 Service identity is not tenant context

A service token identifies the workload, not the user environment it is processing.

When a workflow or event contains an `environment_id` or `account_id`:

1. Treat it as an identifier, not proof of authorization.
2. Authenticate the worker using its service token.
3. Resolve the environment through a trusted control-plane API or trusted local deployment configuration.
4. Verify the service is permitted to perform the requested operation for that environment.
5. Obtain database/object-store credentials from the secrets manager.
6. Execute only against the resolved environment.

Do not allow arbitrary environment IDs in queue payloads to grant cross-user access.

### 10.3 Temporal workflows

- Do not put access tokens, client secrets, source credentials, raw email bodies, MIME bytes, attachment content or embeddings in workflow inputs, signals or history.
- Pass minimal identifiers: environment ID, account ID, source account ID, resource ID, generation, event ID and operation type.
- Temporal workers obtain service tokens independently when calling protected APIs.
- Use Temporal's configured TLS/mTLS and namespace/task-queue isolation. Do not assume Keycloak automatically secures Temporal's frontend or worker protocol.
- Keep tenant/environment validation in activities that resolve the trusted environment before touching its data.

---

## 11. Infrastructure authentication boundaries

Keycloak should not be forced into protocols and components that use different security mechanisms.

| Component | Authentication approach |
|---|---|
| Rosalind Web / CLI / MCP | Keycloak OIDC access tokens |
| FastAPI APIs | Validate Keycloak access tokens |
| Roundcube | Keycloak OAuth2, subject to routing POC |
| Stalwart JMAP / IMAP / SMTP | Stalwart external OIDC directory and access-token validation |
| Background workers | Keycloak service identity for internal APIs; separate source credentials where needed |
| PostgreSQL | Dedicated database roles/passwords or supported certificate-based auth; credentials from secrets manager |
| SeaweedFS S3 API | S3-compatible credentials or scoped temporary credentials |
| Temporal | TLS/mTLS and Temporal's supported service authentication configuration |
| Ollama / model runtime | Private network binding and service-level network access controls; do not expose unauthenticated model endpoints publicly |

Database roles should be least-privileged. For example, the source worker should not have unrestricted access to indexing-owned tables, and the indexing worker should not have permission to modify source records. The precise role/schema grants should align with the service-owned PostgreSQL schemas.

---

## 12. Shared identity module and code organisation

Create a reusable identity module so each API does not implement OIDC validation, account mapping and environment resolution independently.

Suggested structure:

```text
rosalind/
├── modules/
│   └── identity/
│       ├── domain/
│       │   ├── principal.py
│       │   ├── account.py
│       │   ├── identity.py
│       │   └── environment.py
│       ├── application/
│       │   ├── authenticate_request.py
│       │   ├── resolve_account.py
│       │   ├── resolve_environment.py
│       │   └── obtain_service_token.py
│       ├── ports/
│       │   ├── identity_provider.py
│       │   ├── account_repository.py
│       │   ├── environment_repository.py
│       │   └── secret_provider.py
│       └── infrastructure/
│           ├── oidc/
│           │   ├── discovery.py
│           │   ├── jwt_validator.py
│           │   └── jwks_cache.py
│           ├── keycloak/
│           │   └── token_client.py
│           └── control_postgres/
│               ├── account_repository.py
│               └── environment_repository.py
│
├── apps/
│   ├── control_api/
│   ├── rag_api/
│   ├── connector_worker/
│   ├── processing_worker/
│   ├── indexing_worker/
│   └── migration_worker/
```

Keep the core identity domain independent of Keycloak-specific claims and SDK types. Keycloak is an OIDC adapter. The rest of the application should depend on stable Rosalind `Principal`, `Account` and `ResolvedEnvironment` contracts.

### 12.1 Request principal

After successful validation and account mapping, create an internal principal similar to:

```python
@dataclass(frozen=True)
class Principal:
    account_id: UUID
    issuer: str
    subject: str
    client_id: str
    scopes: frozenset[str]
    roles: frozenset[str]
```

Do not pass the raw JWT throughout the application unless a downstream delegated call specifically requires it. Prefer passing the validated principal and explicit operation context.

---

## 13. Account lifecycle and identity operations

Define explicit lifecycle operations rather than assuming Keycloak user status alone represents Rosalind account status.

### 13.1 Registration

1. User registers/authenticates with Keycloak.
2. Rosalind receives a validated identity.
3. Control plane finds `(iss, sub)` in `account_identities`.
4. If no mapping exists, apply the configured account-provisioning policy (self-service registration or invitation-only).
5. Create the internal `account` and identity mapping transactionally.
6. Provision the personal data environment through the existing environment-provisioning workflow.
7. Mark the account/environment active only when required setup and migrations succeed.

Do not create an environment merely because an untrusted token contains an email claim. Registration must follow an explicit account-creation policy.

### 13.2 Account suspension or deletion

When an account is suspended:

- Mark the Rosalind account inactive in the control plane.
- Revoke Keycloak sessions/refresh tokens as appropriate.
- Reject new API requests after the documented revocation delay.
- Stop or cancel background workflows where required.
- Revoke source credentials and service grants associated with the account where appropriate.
- Preserve or delete the personal data environment according to a separate, explicit retention/deletion workflow.

Disabling Keycloak authentication does not automatically suspend a Stalwart mailbox or delete source data. Coordinate those actions through explicit lifecycle workflows.

### 13.3 Account linking

Allow additional identity providers only through an authenticated linking flow that proves control of both identities. Never merge two accounts solely because their email claims match.

---

## 14. Security requirements

### 14.1 Transport and secrets

- Require TLS for Keycloak, public APIs, Roundcube and Stalwart when exposed beyond a private local development network.
- Keep client secrets, signing keys, source tokens, database credentials and S3 credentials in a secrets manager or protected local secret store.
- Never log Authorization headers, access tokens, refresh tokens or client secrets.
- Use exact redirect URI allowlists; no broad wildcard redirects in production.
- Restrict CORS origins to known clients.
- Apply rate limits to login callbacks, token-dependent endpoints and account lookup paths.
- Protect Keycloak administrator access separately from ordinary application access.

### 14.2 Tenant isolation

Authentication is not tenant isolation. Every data access must be scoped to the environment resolved from the authenticated internal account or trusted service context.

Test negative cases, including:

- User A changes a requested environment ID to User B's environment.
- A valid token for the control API is replayed against the RAG API.
- A token from an untrusted issuer is presented.
- An ID token is presented as an API access token.
- A service token for the indexing worker attempts a source integration operation.
- A workflow payload is modified to reference another user's environment.
- A suspended account reuses an unexpired access token.

### 14.3 Logging and audit

Log authentication outcomes and operational identifiers, not personal content.

Recommended fields:

- Request/correlation ID.
- `account_id` and `environment_id` after trusted resolution.
- Issuer and client ID (avoid unnecessary raw subject exposure in ordinary logs).
- Authentication outcome and failure category.
- API audience and required scope/role result.
- Service client identity for machine requests.

Do not log raw JWTs, email contents, prompts, extracted text or embeddings. Keep security audit records in a controlled store with a defined retention policy.

---

## 15. Testing strategy and acceptance criteria

### 15.1 Keycloak/OIDC tests

- Web Authorization Code + PKCE login and callback.
- CLI Device Authorization or PKCE login.
- Access-token validation against JWKS.
- Key rotation and unknown `kid` handling.
- Wrong issuer and wrong audience rejection.
- Expired and not-yet-valid token rejection.
- ID-token and refresh-token rejection at APIs.
- Required scope/role enforcement.
- Untrusted issuer rejection without dynamic discovery.

### 15.2 Account and environment resolution tests

- Valid `(iss, sub)` maps to the correct internal account.
- Same email from a different issuer does not automatically merge accounts.
- Linked identities resolve to the explicitly linked account.
- Inactive account is denied.
- Account can resolve only its own environment(s).
- Unknown, suspended or provisioning environments are denied.
- No raw database credentials leave trusted server-side components.

### 15.3 Service identity tests

- Each service obtains a token using its own client credentials.
- Tokens have the intended audience and scopes.
- A worker cannot call APIs outside its service permissions.
- Client-secret/private-key rotation works.
- Workflow histories contain no tokens or source credentials.
- Environment IDs in jobs are re-resolved and validated before data access.

### 15.4 Stalwart tests

- Stalwart validates Keycloak JWT signature, issuer, audience and scopes.
- Wrong audience, wrong issuer and expired tokens are rejected.
- Mailbox identity claim maps to the correct pre-provisioned Stalwart account.
- Existing per-profile account routing remains correct.
- Read-only source integration permissions are enforced at the server where supported.
- Token refresh, expiry and revocation behaviour are documented and tested.

### 15.5 Roundcube integration spike

Treat this as a separate gating work item:

- Confirm the installed Roundcube version and generic OAuth2 configuration.
- Verify Keycloak token-endpoint client authentication compatibility.
- Verify Roundcube receives the mailbox identity claim.
- Verify XOAUTH2 support in both IMAP and SMTP paths.
- Verify the existing `virtuser_query` dynamic host routing with OAuth enabled.
- If incompatible, test a stable mail gateway or per-profile Roundcube deployment.
- Do not remove password login until the full flow has passed end-to-end tests.

### 15.6 Overall acceptance criteria

The unified identity milestone is complete when:

1. A user can authenticate through Keycloak and call the Rosalind APIs with a valid, audience-restricted access token.
2. The control plane maps the token identity to exactly one internal account.
3. The account resolves only to its authorised personal data environment(s).
4. User-facing applications do not store or send database credentials.
5. Each background service authenticates with a distinct service identity.
6. Workers cannot obtain arbitrary user database access by changing job payload identifiers.
7. Stalwart accepts properly scoped Keycloak access tokens for the validated mail protocols.
8. Roundcube's compatibility with dynamic per-profile routing is proven, or a documented alternative is selected while the existing login path remains available.
9. Account suspension, session revocation and source/mailbox lifecycle actions have explicit, tested behaviour.
10. Negative cross-account and cross-environment access tests pass.

---

## 16. Implementation roadmap

### Milestone 1 — Keycloak foundation

- Add Keycloak to local Docker Compose.
- Create versioned realm/client configuration for development.
- Configure HTTPS-compatible local callback strategy (localhost/mkcert as appropriate).
- Define issuer, audiences, scopes and signing configuration.
- Establish secure bootstrap administrator and secret handling.

### Milestone 2 — Control-plane account and identity model

- Add `control.accounts` and `control.account_identities` through the existing Alembic/control-plane migration process.
- Ensure `UNIQUE(issuer, subject)`.
- Relate environments to internal `account_id`.
- Implement explicit account creation and identity-linking rules.
- Implement the environment resolver.

### Milestone 3 — Shared OIDC validation and API protection

- Implement trusted-issuer configuration and OIDC discovery.
- Implement JWKS caching and JWT access-token validation.
- Enforce issuer, audience, expiry, algorithm, client and scope checks.
- Add FastAPI dependencies/middleware that produce a Rosalind `Principal`.
- Protect the control-plane and RAG APIs.
- Add cross-environment negative tests.

### Milestone 4 — User-facing application clients

- Integrate the Web UI with Authorization Code + PKCE.
- Integrate the CLI with Device Authorization or PKCE.
- Define MCP OAuth integration according to supported client flow.
- Implement secure logout and token handling.

### Milestone 5 — Machine identities

- Register separate clients for source, content, indexing, migration and control workers.
- Configure Client Credentials and narrow scopes/roles.
- Add a service-token provider to the shared identity module.
- Integrate service authentication with internal APIs.
- Ensure Temporal payloads contain identifiers only and workers independently resolve environments.

### Milestone 6 — Stalwart OIDC integration

- Configure Keycloak as Stalwart's external OIDC provider.
- Configure claim mapping, audience and mail scopes.
- Update Stalwart provisioning templates.
- Test JMAP, IMAP and SMTP authentication.
- Test mailbox suspension and token expiry/revocation behaviour.
- Keep mailbox provisioning separate from user authentication.

### Milestone 7 — Roundcube OAuth2 proof of concept

- Register a confidential Roundcube client.
- Configure generic OAuth2 and callback.
- Test token exchange and XOAUTH2.
- Test the existing `virtuser_query` host routing.
- Select a stable mail gateway or per-profile Roundcube alternative if required.
- Remove the old password path only after acceptance criteria pass.

### Milestone 8 — Production hardening

- TLS for all external and cross-host communication.
- Client and key rotation procedures.
- Account suspension, logout and revocation tests.
- Keycloak backup and restore.
- Monitoring for authentication failures and token-validation errors.
- Security review of redirect URIs, audiences, scopes, CORS and service clients.
- Document recovery procedures if Keycloak is unavailable.

---

## 17. Operational considerations

### 17.1 Keycloak availability

Keycloak becomes a critical dependency for new login and token issuance. APIs that validate signed JWT access tokens locally using cached JWKS may continue validating already-issued tokens during a temporary Keycloak outage, subject to token expiry and account-status checks. New logins and refreshes will be unavailable.

Define:

- Keycloak backup and restore.
- Database backup and restore.
- Signing-key backup/rotation and recovery.
- Health checks and alerting.
- Upgrade/rollback procedure.
- Expected authentication availability and recovery objectives.

Do not make every API request synchronously call Keycloak for JWT validation. Use local signature verification with cached JWKS; use introspection only where a specific flow requires online token-state checking.

### 17.2 Issuer portability

Do not scatter issuer URLs, realm names, client IDs or audience strings throughout application code. Load trusted OIDC provider configuration per deployment/environment.

The shared identity module should be provider-neutral. Keycloak-specific administration/provisioning automation may live in a Keycloak adapter, while application authentication uses standard OIDC discovery and JWT validation.

### 17.3 Local development

For local development:

- Use a dedicated development realm and disposable test users.
- Use non-production signing keys and client credentials.
- Bind Keycloak admin and database ports to loopback unless intentionally exposed.
- Use stable local hostnames for issuer URLs; the issuer in tokens must exactly match the configured issuer.
- Keep local mail transport on the private Docker network, but introduce TLS before exposing any service outside the host/private development network.

---

## 18. Explicit non-goals

This implementation does not deliver:

- The full Rosalind authorization/policy engine.
- Agent-scoped sensitive-topic policies.
- Semantic or cumulative inference controls.
- A complete disclosure ledger.
- Automatic account merging based on email.
- Automatic mailbox provisioning from Keycloak sign-up.
- Direct Keycloak authentication to PostgreSQL or SeaweedFS by default.
- A requirement that every internal protocol use OIDC bearer tokens.
- A guarantee that access tokens are instantly revoked without an online status check.

Those are separate capabilities or integration decisions. Basic authentication, account status, service identity, tenant/environment isolation and least-privilege access are in scope now.

---

## 19. Official technical references

- [Keycloak — Securing applications and services with OpenID Connect](https://www.keycloak.org/securing-apps/oidc-layers)
- [Keycloak — Server Administration Guide](https://www.keycloak.org/docs/latest/server_admin/)
- [Keycloak — Service accounts and Client Credentials](https://www.keycloak.org/docs/latest/server_admin/#_service_accounts)
- [Stalwart — External OpenID Connect directory](https://stalw.art/docs/auth/directories/oidc/)
- [Stalwart — OpenID Connect authentication backend](https://stalw.art/docs/auth/backend/oidc/)
- [Roundcube — OAuth2 configuration](https://github.com/roundcube/roundcubemail/wiki/Configuration%3A-OAuth2)
- [OpenID Connect Core 1.0](https://openid.net/specs/openid-connect-core-1_0.html)
- [OAuth 2.0 Security Best Current Practice (RFC 9700)](https://www.rfc-editor.org/rfc/rfc9700.html)

Vendor integration details can change by version. Confirm all Keycloak, Stalwart and Roundcube configuration against the exact versions deployed, especially the Roundcube dynamic-host-routing compatibility described in §8.4.
