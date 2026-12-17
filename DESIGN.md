# Rosalind — Design

**Project:** Rosalind

Rosalind is made of **two independent projects that share one identity and one
per-user data environment**:

- **Project E — Email Service.** A real, self-hosted email service: one isolated
  Stalwart mailbox per user, a shared webmail, a shared SMTP edge, and a control
  plane that provisions and reconciles the fleet.
- **Project R — RAG.** A retrieval system over the user's personal data: it
  synchronises the mailbox into the user's Rosalind data environment, derives
  searchable text, indexes it, retrieves evidence, and exposes it to external
  AI clients through the remote MCP connector.

The two projects are separately deployable and separately reasoned about. They
meet at exactly two seams:

1. **The control registry** (who the user is, and which environment is theirs).
2. **The user's data environment** (where canonical, derived, and index data
   live), with the Email Service acting as the first *source* the RAG reads.

> **The data environment is the product; the email service and the RAG are
> independent producers and consumers of it.**

This document is the stable, current overview. Implementation detail that
changes often — exact DDL, parser internals, prompt text, provider quirks —
lives in the companion docs.

> **Scope note.** The legacy single-process data backend and the legacy CLI are
> retired and are intentionally not described here. Rosalind is now the two
> projects above, running against the shared substrate below.

```text
DESIGN.md                         ← you are here: vision, shape, boundaries
README.md                         ← how to run the local stack
docs/email_rag.md                 ← RAG offline pipeline + online search detail
docs/features/email_rag/emails.md ← email canonicalisation and search planning
docs/rosalind-docker-mvp-implementation-plan.md  ← per-user mail environments
docs/adrs/ADR-001-per-user-mail-environment.md   ← mail isolation decision
docs/adrs/ADR-002-shared-smtp-edge.md            ← SMTP ingress/egress decision
docs/features/smtp_server/…       ← SMTP infrastructure plan
docs/features/source_ingestion/…  ← the three RAG pipeline services, in depth
docs/features/rag/…               ← RAG implementation plan
docs/features/email_server/…      ← historical (superseded) mail stack
docs/schema.md                    ← legacy backend schema (not part of the two projects)
docs/auth.md                      ← historical auth notes; the identity package is authoritative
```

---

## 1. Vision

Rosalind is a personal-data platform. The owner keeps their data; independent
source applications stay authoritative; Rosalind maintains a synchronised,
canonical, searchable representation that software and AI agents can query.

The email work is split deliberately:

- **The Email Service gives the user somewhere to actually live.** It is not a
  throwaway ingestion target. It is a usable mailbox with webmail, JMAP for
  clients, and real inbound/outbound SMTP.
- **The RAG turns that mailbox into retrievable evidence.** It is not the mail
  server. It copies the source data into the owner's Rosalind environment,
  derives text and vectors, and exposes authorized retrieval tools to external
  AI clients through MCP.

Keeping these separate is what lets either side be replaced. The mail service can
change providers or internals without rewriting retrieval; the RAG can add
sources (calendar, contacts, documents) without touching mail delivery.

### 1.1 Three planes

Both projects are organised around three logical planes. They are logical
boundaries, not microservice mandates; locally all three run on one machine.

| Plane | Belongs to | Houses |
|---|---|---|
| **Control plane** | Shared | Accounts, Keycloak principals, environment registry, deployment lifecycle |
| **Personal data plane** | Per user | Canonical records, derived content, indexes, object storage, sync state |
| **Compute plane** | Per project | Mail provisioning/reconcile; source sync, extraction, indexing, retrieval, remote MCP connector |

The **control plane never needs unrestricted access to personal content**. The
**compute plane resolves the user's environment through the registry** and never
trusts a client-supplied account, environment id, or tenant header.

---

## 2. System at a glance

```mermaid
flowchart TB
    Owner["Rosalind user"]

    subgraph Email["Project E — Email Service"]
        direction TB
        Mail["Isolated Stalwart mailbox<br/>one per user"]
        Webmail["Shared Bulwark webmail"]
        SMTP["Shared SMTP edge<br/>Postfix ingress + egress"]
        MailWeb["JMAP gateway<br/>identity-bound routing"]
    end

    subgraph Rag["Project R — RAG"]
        direction TB
        Pipe["Source sync → extract → index"]
        Search["Retrieval + remote MCP connector"]
    end

    subgraph Shared["Shared substrate"]
        direction TB
        KC["Keycloak<br/>identity provider"]
        Registry[("Control registry<br/>accounts · principals · environments")]
        Env[("Per-user data environment<br/>Postgres + object storage")]
    end

    Owner -->|HTTPS| Webmail
    Owner -->|IMAP/JMAP/SMTP| MailWeb
    Owner -->|HTTPS| Search
    Owner -->|SMTP| SMTP

    Webmail -->|JMAP| MailWeb
    MailWeb -->|JMAP| Mail
    SMTP -->|LMTP / mTLS| Mail
    Mail -->|outbound submission| SMTP

    Mail -->|JMAP sync| Pipe
    Pipe -->|writes source/content/indexing| Env
    Search -->|reads index, source| Env
    Search -->|resolve environment| Registry
    MailWeb -->|resolve environment| Registry
    Registry --- KC
```

### 2.1 Repository map

```mermaid
flowchart TB
    Repo["rosalind/"]

    subgraph SharedPkgs["Shared substrate"]
        identity["identity/"]
        contracts["contracts/"]
        keycloak["keycloak/"]
        infra["infra/"]
        docs["docs/"]
        compose["docker-compose.yml · justfile · Caddyfile"]
        eval["eval/ (corpora + gold sets)"]
    end

    subgraph EmailPkgs["Project E — Email Service"]
        control["control-plane/"]
        gateway["jmap-gateway/"]
        bulwark["bulwark/"]
        postfix["infra/postfix/"]
        web["rosalind-web/ · rosalind-app/"]
    end

    subgraph RagPkgs["Project R — RAG"]
        source["source-integration/"]
        content["content-processing/"]
        indexing["indexing/"]
        retrieval["retrieval/"]
        mcp["mcp/"]
    end

    Retired["backend/ · cli/ (retired; out of scope)"]

    Repo --> SharedPkgs
    Repo --> EmailPkgs
    Repo --> RagPkgs
    Repo -.-> Retired
```

Each project directory is a self-contained Python package (or an infra bundle)
with its own tests and, where it owns state, its own Alembic history. Shared
behaviour lives in `identity` and `contracts`, not in a shared application layer.

---

## 3. Shared foundations

These invariants apply to both projects. Where a project needs a variation, it is
stated explicitly in that project's section.

### 3.1 Hexagonal code layering

Every service follows the same shape:

```text
adapters ──► application ──► domain
```

- **`domain/`** — values, entities, pure rules. No SQLAlchemy, FastAPI, Temporal,
  provider SDKs, or LLM clients.
- **`application/`** — use cases and **ports** (`Protocol`s). Imports ports, never
  concrete adapters.
- **`adapters/inbound/`** — drives the app: HTTP, Temporal workers, JMAP proxy.
- **`adapters/outbound/`** — driven by the app: Postgres, S3, JMAP client,
  Keycloak, Docker, embeddings.
- The worker/app bootstrap is the only composition root that wires adapters.

This is what makes "client-independent" and "swap the model / runtime / provider"
enforceable rather than aspirational.

### 3.2 Identity is delegated; authentication is not authorization

Keycloak is the sole authentication authority. Rosalind:

- validates bearer tokens locally against the realm's JWKS;
- maps `(issuer, subject)` to a Rosalind **account**, just-in-time and
  idempotently;
- **never** identifies or merges accounts by email or profile claims;
- never issues credentials, stores passwords, or renders a login form.

The shared `identity` package implements one `Authenticator` used by every
service and exposes a `TokenVerifier` port. Concrete OIDC/JWT adapters live in
adapters only. Email and RAG each bind their own audience/client but share the
same account/`(iss, sub)` semantics.

```text
Keycloak JWT (iss, sub) ──► control.principals ──► control.accounts ──► environment
```

Knowing *who* is calling does not grant access to a resource. Each project
re-checks the account status, environment ownership, and (for RAG) the
server-resolved source-account scope on every request. Advanced agent-scoped
authorization is deferred ([§25](#25-deliberately-deferred)).

### 3.3 The control registry is the source of truth for environments

`control` schema (database `rosalind_control`):

| Table | Purpose |
|---|---|
| `control.accounts` | Rosalind product account; `status` ∈ `active/suspended/deleted` |
| `control.principals` | Keycloak binding: `(issuer, subject)` → `account_id`; optional `mail_address` |
| `control.environments` | RAG/data environment registry: deployment type, database, cluster, secret ref, status |
| `control.mail_environments` | Email environment registry: per-user Stalwart runtime, storage, endpoints, lifecycle |
| `control.mail_relay_credentials` | Per-environment SMTP submission SASL verifier (never plaintext) |
| `control.migration_releases`, `control.database_migration_runs` | Fleet migration bookkeeping |

`(issuer, subject)` is the only account key. `mail_address` is provisioning
metadata captured from `preferred_username`, never identity.

### 3.4 One user → one environment, fail closed

Every request and every background activity resolves the environment from the
registry, scoped to the authenticated account. Missing, ambiguous, suspended, or
not-ready environments **fail closed** — they never fall back to a default or to
another user's environment. A client-supplied environment id can only *narrow*
what the account already owns, never expand it.

### 3.5 Contracts are versioned and content-free

The shared `contracts` package (pure standard library) defines:

- **Event envelopes** (`EventEnvelope`) and typed payloads for every pipeline
  hand-off.
- **Read-only table column contracts** between services (no shared ORM models,
  no cross-service foreign keys).
- **The retrieval wire contract** between retrieval and the MCP connector.

Events and workflow arguments carry **identifiers, hashes, counts, and
references only**. Never bodies, addresses, raw MIME, attachment bytes,
embeddings, credentials, or tokens. This makes it structurally hard to leak
content into Temporal history or a message queue.

### 3.6 Temporal orchestrates; it is not the source of truth

Temporal runs durable workflows and activities for all asynchronous work.
Postgres (with a transactional outbox) is the durable source of truth. The rule
is consistent across services:

1. Commit the data change **and** the outbox row in one transaction.
2. A relay publishes the outbox row and starts the downstream workflow.
3. Consumers are idempotent; duplicate or delayed events are harmless.

Dispatch is at-least-once: relays claim bounded batches with row leases
(`FOR UPDATE SKIP LOCKED`), use deterministic business-key workflow ids, treat an
already-started matching workflow as successful duplicate delivery, retry
transient failures with backoff, and quarantine events that can never be
dispatched. Historical backfills run on a separate `maintenance` task queue. See
[`ADR-004`](docs/adrs/ADR-004-outbox-leases-and-deterministic-workflow-ids.md).

### 3.7 Raw evidence first; derived data is rebuildable

The RAG pipeline preserves evidence before interpreting it: the raw email
snapshot is captured before any parsing, and every downstream layer is derived,
versioned, and rebuildable. The Email Service owns the authoritative mailbox;
Rosalind never edits source messages.

### 3.8 Data minimisation and privacy

- Personal content is never logged. Logs, metrics, and traces use ids, counts,
  timings, and fingerprints.
- Secrets live in a secret store, referenced by id; never in rows, events, logs,
  or images.
- The control plane does not read personal content.
- Raw sources and derived content are encrypted at rest and covered by the same
  retention/deletion policy.

---

# Part I — Project E: Email Service

## 4. What the Email Service is

A self-hosted mail service where **each user gets a dedicated, isolated Stalwart
instance** with its own persistence boundary, while webmail, identity, SMTP
delivery, and lifecycle management are shared.

Responsibilities:

- Run one Stalwart mailbox per user (JMAP, IMAP, SMTP submission, storage).
- Provision, upgrade, reconcile, suspend, and delete those environments.
- Expose JMAP to browsers through an identity-bound gateway.
- Provide shared webmail (Bulwark) and onboarding.
- Receive inbound mail, deliver outbound mail, and route user-to-user mail, with
  a durable shared SMTP edge.
- Keep the routing projection that Postfix reads, without exposing the control
  database.

Non-responsibilities: mail is not parsed, indexed, or answered here. That is the
RAG project. The Email Service is authoritative for mail state.

## 5. Architecture

```mermaid
flowchart TB
    Browser["Browser"] -->|HTTPS| Caddy["Caddy dev edge"]
    Caddy -->|mail.rosalind.test| Bulwark["Bulwark webmail"]
    Caddy -->|jmap.rosalind.test| Gateway["JMAP gateway"]
    Caddy -->|app.rosalind.test| Onboard["Onboarding app +<br/>control-plane API"]
    Caddy -->|auth.rosalind.test| KC["Keycloak"]

    Bulwark -->|JMAP| Gateway
    Gateway -->|validate token| KC
    Gateway -->|resolve environment| Registry[("control registry")]
    Gateway -->|JMAP, private| Stalwart["User's Stalwart pod"]

    Onboard -->|provision/status| Registry
    Onboard -->|start workflow| Temporal["Temporal"]
    Temporal --> Worker["Control-plane worker<br/>(Docker provisioner)"]
    Worker -->|create/attach/configure| Stalwart
    Worker -->|issue certs/creds, routes| Registry

    Internet["Internet MX"] -->|SMTP :25| Ingress["Postfix ingress"]
    Ingress -->|lookup| Routing[("mail_routing<br/>projection")]
    Ingress -->|LMTP mTLS| Stalwart
    Stalwart -->|authenticated submission| Egress["Postfix egress"]
    Egress -->|DNS MX| Internet
    Egress -->|internal delivery| Ingress
    Egress -->|SASL check| Dovecot["Dovecot SQL passdb"]
    Dovecot -->|read verifier| Routing
```

### 5.1 Components

| Component | Responsibility |
|---|---|
| **Keycloak** | Authentication/identity (one realm, shared SSO across webmail, onboarding, JMAP) |
| **Control-plane API** | Authenticated onboarding: `ensure`/`status`; starts provisioning; never talks to Docker |
| **Control-plane worker** | Temporal worker and Docker provisioner; the only process with Docker socket access |
| **Temporal** | Durable provisioning, reconciliation, upgrade workflows |
| **Environment registry** | `control.*`: account → environment mapping, status, endpoints, secrets refs |
| **Stalwart (per user)** | Mailbox server and persistence boundary; JMAP, IMAP, SMTP submission, LMTP |
| **JMAP gateway** | Validates token, resolves the caller's ready environment, proxies JMAP, rewrites URLs |
| **Bulwark** | Shared webmail; talks to Stalwart only through the gateway |
| **Caddy (dev)** | HTTPS edge for `*.rosalind.test` |
| **Postfix ingress** | Public MX on `:25`, recipient validation, durable queue, LMTP delivery |
| **Postfix egress** | Authenticated submission relay, sender binding, durable queue, remote delivery |
| **Dovecot (auth)** | SQL SASL passdb for egress, reading only relay verifiers |
| **mail-postgres / mail-seaweedfs** | Shared infrastructure; one database and one bucket per user |

### 5.2 Mail data model (`control` schema)

```text
control.accounts
  account_id uuid PK
  status text            -- active / suspended / deleted
  created_at, updated_at

control.principals
  issuer, subject        -- PK, Keycloak identity
  account_id uuid FK -> accounts
  mail_address text?     -- unique while non-null; not identity
  created_at

control.environments                 -- RAG/data environment registry (shared with Project R)
  environment_id uuid PK
  user_id uuid?
  deployment_type        -- rosalind / user_controlled / local
  postgres_cluster_id, database_name, region
  credentials_secret_ref
  status                 -- provisioning / active / suspended / migrating / unavailable

control.mail_environments            -- one live row per account
  environment_id uuid PK
  account_id uuid FK -> accounts
  status                 -- requested/provisioning/ready/suspended/deleting/deleted/failed
  runtime_type           -- docker
  runtime_ref, private_endpoint, volume_ref
  lmtp_host, lmtp_port
  postgres_cluster_id, database_name, database_secret_ref
  s3_bucket, s3_secret_ref, object_prefix, config_ref
  config_version int
  provisioning_operation_id
  last_readiness_at, last_readiness_ok
  failure_code, failure_message, timestamps

control.mail_relay_credentials
  environment_id uuid PK FK -> mail_environments
  username text unique
  password_verifier text        -- {SSHA256}; no plaintext
  status, timestamps
```

Partial unique index `uq_mail_environments_account_live` enforces at most one
non-`deleted` environment per account.

## 6. Environment lifecycle

```mermaid
stateDiagram-v2
    [*] --> requested
    requested --> provisioning
    requested --> failed
    requested --> deleted
    provisioning --> ready
    provisioning --> failed
    ready --> suspended
    ready --> deleting
    ready --> failed
    suspended --> ready
    suspended --> deleting
    suspended --> failed
    deleting --> deleted
    deleting --> failed
    failed --> provisioning
    failed --> deleting
    deleted --> [*]
```

Rules:

- Only `ready` is routable. Every other state fails closed at the gateway and
  SMTP edge.
- Suspension preserves data; deletion is an explicit, ordered teardown that
  stops routing before removal.
- Transitions are validated in the domain; retries are idempotent and never
  create duplicate containers/volumes.

### 6.1 Provisioning and reconciliation

```mermaid
sequenceDiagram
    participant U as User
    participant App as Onboarding app
    participant API as Control-plane API
    participant T as Temporal
    participant W as Worker (provisioner)
    participant D as Docker
    participant DB as Control registry

    U->>App: register / sign in
    App->>API: POST ensure (bearer token)
    API->>API: authenticate, resolve account
    API->>DB: find live mail environment
    alt none / failed
        API->>T: start ProvisionMailEnvironmentWorkflow
        T->>W: provision activity
        W->>D: create volume/database/bucket
        W->>D: issue certs + relay credential
        W->>D: render plan, start Stalwart, attach gateway
        W->>D: run mTLS LMTP readiness probe
        W->>DB: mark ready, publish route, store config version
    end
    API-->>App: status (ready / provisioning / failed)
    App->>U: redirect to webmail when ready
```

A **reconciler** runs on worker startup and on an interval:

- reattaches the shared JMAP gateway to every `ready` environment network;
- re-applies the rendered Stalwart plan to environments whose `config_version` is
  behind `CURRENT_MAIL_CONFIG_VERSION`;
- finds signed-up accounts without a live environment and starts provisioning.

This makes gateway/Caddy recreation and plan upgrades self-healing without manual
SQL or container surgery.

## 7. Access: webmail, JMAP, and onboarding

### 7.1 JMAP gateway routing

```mermaid
sequenceDiagram
    participant B as Browser (Bulwark)
    participant G as JMAP gateway
    participant K as Keycloak
    participant R as Control registry
    participant S as User's Stalwart

    B->>G: JMAP request + bearer token
    G->>K: verify token (JWKS, iss, aud, exp)
    G->>R: (iss,sub) -> account -> ready mail environment
    alt no ready environment
        G-->>B: fail closed (no default route)
    else ready
        G->>S: proxy JMAP (private endpoint)
        S-->>G: response
        G->>G: rewrite session/API/upload/download/push URLs to public gateway
        G-->>B: response (private URLs never exposed)
    end
```

- The route comes only from a validated token, never a header, hostname, or
  client-supplied environment id.
- Stalwart independently authenticates the user; routing is not authorization.
- Bulwark holds no per-user server list and never sees private endpoints.
- A separate **internal, mTLS-only listener** serves server-side source
  integration. It requires a workload client certificate, accepts HTTP Basic
  **app passwords only**, resolves `mailbox → account → ready environment` from
  the control registry, and rejects user bearer tokens. Stalwart validates the
  app password and enforces its read-only permissions. See
  [`ADR-005`](docs/adrs/ADR-005-jmap-worker-credential-model.md).

### 7.2 Onboarding

- The onboarding app reuses the public Keycloak client and calls the authenticated
  control-plane API.
- `POST /api/mail/onboarding/ensure` creates the account/principal on first use,
  starts provisioning if needed, and returns status.
- `GET /api/mail/onboarding/status` reports lifecycle state. It never returns
  private endpoints or secrets.
- The app polls, then redirects to Bulwark on `ready`, reusing the Keycloak SSO
  session.

## 8. SMTP edge

Ingress and egress are **separate Postfix roles with separate queues and trust
boundaries**. They share an image, not a policy.

```mermaid
flowchart LR
    subgraph Internet["Internet"]
        ExtMTA["Sending MTA"]
        DestMTA["Destination MTA"]
    end

    subgraph Edge["Shared SMTP edge"]
        Ingress["Postfix ingress<br/>:25 public, :2525 internal"]
        Egress["Postfix egress<br/>authenticated submission"]
        Dovecot["Dovecot SQL passdb"]
        Routing[("mail_routing<br/>domains · mailbox_routes")]
    end

    subgraph Users["Per-user Stalwart"]
        A["Stalwart A<br/>LMTP :24 mTLS"]
        B["Stalwart B<br/>LMTP :24 mTLS"]
    end

    ExtMTA -->|SMTP| Ingress
    Ingress -->|recipient lookup| Routing
    Ingress -->|LMTP mTLS| A
    Ingress -->|LMTP mTLS| B

    A -->|authenticated submission| Egress
    B -->|authenticated submission| Egress
    Egress -->|SASL check| Dovecot
    Dovecot -->|read verifier| Routing
    Egress -->|DNS MX| DestMTA
    Egress -->|hosted domain: internal| Ingress
```

### 8.1 Message flows

- **Inbound:** public ingress validates the hosted domain and recipient at `RCPT`,
  durably queues, then delivers over mTLS LMTP to the recipient's Stalwart. An
  unknown recipient is rejected during SMTP; a registry outage temporary-fails.
- **Outbound:** a Stalwart submits to the egress smart host with a per-environment
  credential. Egress verifies SASL, binds the credential to allowed envelope
  senders, queues, then delivers to remote MX or loops back to ingress for
  hosted domains.
- **User→user:** all outbound goes through egress; hosted recipients are handed to
  the ingress internal listener, avoiding public MX hairpinning and loops.

### 8.2 Routing projection

Postfix never reads `control.*`. It reads a deliberately narrow projection
through a least-privilege role:

```text
mail_routing.domains        -- hosted relay domains (status)
mail_routing.mail_domains   -- view over domains
mail_routing.mailbox_routes -- view over control.principals + mail_environments
  address, mailbox_id, instance_id, lmtp_host, lmtp_port,
  status (ready -> active), route_version, updated_at
```

Routes become `active` only once the environment is `ready` and its LMTP listener
has passed the mTLS probe. A route change needs no Postfix reload.

### 8.3 PKI and mTLS

- A small internal CA issues per-environment server certificates and one ingress
  client certificate.
- LMTP uses implicit TLS and requires the ingress client certificate.
- The CA private key is never mounted into application containers; only the
  specific cert/key material each container needs is mounted.
- Certificates and relay credentials are part of provisioning and are rotated
  deliberately.

## 9. Networking and isolation

```mermaid
flowchart TB
    Default["default network<br/>Caddy · onboarding API · Bulwark<br/>JMAP gateway · Postfix ingress/egress · Dovecot · Postgres"]
    MailEdge["rosalind-mail-edge<br/>Postfix ingress/egress · every Stalwart pod"]
    EdgeInternal["rosalind-mail-edge-internal<br/>Postfix ingress <-> egress only; tenants never join"]
    PrivA["User A private network<br/>Stalwart A + gateway attachment"]
    PrivB["User B private network<br/>Stalwart B + gateway attachment"]

    Default --- MailEdge
    MailEdge --- EdgeInternal
    MailEdge --- PrivA
    MailEdge --- PrivB
    Default -.->|gateway proxies JMAP| PrivA
    Default -.->|gateway proxies JMAP| PrivB
```

- Stalwart ports are not published to the host or internet.
- The gateway and SMTP edge reach only the private networks they need.
- Tenant containers cannot reach another tenant's private environment.
- The control worker's Docker socket access is treated as host-root and isolated.
- Browser-facing origins share `*.rosalind.test` (dev) so SSO, CORS, and cookies
  align.

## 10. Email Service status and testing

Implemented and exercised end to end: provisioning, per-user isolation, gateway
routing and URL rewriting, Bulwark OIDC webmail, SMTP ingress/egress/internal
delivery, mTLS LMTP, routing projection, plan upgrades via config version, and
onboarding.

Tests cover: lifecycle transitions and idempotency; certificate/credential
issuance; routing views following lifecycle; Stalwart plan rendering; mTLS probes;
cross-tenant routing negatives; and SMTP delivery/queue behavior. See
[`docs/adrs/ADR-002-shared-smtp-edge.md`](docs/adrs/ADR-002-shared-smtp-edge.md).

---

# Part II — Project R: RAG

## 11. What the RAG is

A personal-data retrieval system over a user's data environment. Its first
source is the mailbox the Email Service runs, but the architecture is
source-neutral. External AI clients connect through Rosalind's remote MCP
connector; Rosalind does not run an LLM runtime.

Responsibilities:

- Synchronise sources (initially Stalwart over JMAP) into the user's environment.
- Capture raw evidence immutably.
- Derive normalised text and extract attachment text.
- Chunk, embed, and index for retrieval.
- Serve structured, lexical, semantic, and hybrid search.
- Expose authorized retrieval tools to external AI clients through the remote
  MCP connector.

Non-responsibilities: it does not own the mail server, send mail, edit source
data, or host/configure the AI model runtime. Search and retrieval must work
**without** an LLM.

## 12. The RAG data plane and services

```mermaid
flowchart TB
    subgraph Compute["Compute plane (independently deployable)"]
        SI["source-integration<br/>JMAP connector"]
        CP["content-processing<br/>MIME + attachments"]
        IDX["indexing<br/>chunk + embed"]
        RET["retrieval<br/>FastAPI search"]
        MCP["mcp<br/>remote connector"]
        EXT["External AI client<br/>runs outside Rosalind"]
    end

    subgraph Shared["Shared packages"]
        CON["contracts<br/>events · schema views · retrieval wire"]
        ID["identity<br/>auth + environment resolution"]
    end

    subgraph Data["Personal data plane (per user)"]
        SRC[("source schema")]
        CNT[("content schema")]
        IND[("indexing schema")]
        OBJ[("object storage<br/>raw + artifacts")]
    end

    Stalwart["Stalwart mailbox"] -->|JMAP| SI
    SI -->|raw snapshot| OBJ
    SI -->|canonical envelope| SRC
    SI -->|raw_captured event| CP
    CP -->|read raw| OBJ
    CP -->|derived text| CNT
    CP -->|content.ready event| IDX
    IDX -->|read source+content| SRC
    IDX -->|read source+content| CNT
    IDX -->|chunks + vectors| IND
    RET -->|read| SRC
    RET -->|read| IND
    EXT -->|OAuth + MCP| MCP
    MCP -->|internal mTLS HTTP| RET

    SI --- CON
    CP --- CON
    IDX --- CON
    RET --- CON
    MCP --- CON
    RET --- ID
    MCP --- ID
```

### 12.1 Service catalog

| Service | Package | Role | Orchestration |
|---|---|---|---|
| **source-integration** | `rosalind_source_integration` | JMAP sync, raw capture, source lifecycle | Temporal `SourceAccountWorkflow` on `source-jmap-io` |
| **content-processing** | `rosalind_content_processing` | MIME parsing, body normalisation, attachment text | `ProcessEmailWorkflow` / `DeleteEmailContentWorkflow` on `content-processing` |
| **indexing** | `rosalind_indexing` | Chunking, BGE-M3 embeddings, lexical/vector index rows | `IndexContentWorkflow`, reindex/activate/reconcile on `indexing` |
| **retrieval** | `rosalind_retrieval` | Read-only hybrid search API | FastAPI (synchronous, bounded) |
| **mcp** | `rosalind_mcp` | Remote MCP connector: OAuth, connector grants, retrieval tools | MCP Streamable HTTP |
| **contracts** | `rosalind_contracts` | Pure event/schema/retrieval contracts | — |
| **identity** | `rosalind_identity` | Shared auth + environment resolution | — |

Each service owns its schema and its Alembic history. There are **no
cross-service foreign keys**; references are stable UUIDs validated in
application code.

## 13. Offline pipeline

```mermaid
flowchart LR
    A["Stalwart<br/>JMAP state"] --> B["Source sync<br/>source.emails"]
    A -->|blob download| C["Raw .eml<br/>object storage"]
    B --> D["raw_captured<br/>outbox event"]
    C --> E["MIME parse<br/>+ body select"]
    D --> E
    E --> F["Normalised body<br/>content.extracted_contents"]
    E --> G["Attachment text<br/>per blob"]
    F --> H["content.ready"]
    G --> H
    H --> I["Chunk<br/>deterministic, versioned"]
    I --> J["Embed BGE-M3<br/>halfvec(1024)"]
    I --> K["BM25 rows<br/>pg_search"]
    J --> L[("indexing.chunks/embeddings")]
    K --> L
```

Every stage is a deterministic transformation with a version stamp. Re-running a
stage with the same inputs and the same version is a no-op; changing the version
invalidates only the affected rows.

### 13.1 Source integration

Owns the source connection, checkpoints, lifecycle, and raw capture. It treats
mail content as opaque bytes.

- **Initial sync:** capture the base JMAP email state, enumerate mailboxes and
  emails in bounded pages, persist envelopes, then drain changes since the base
  state.
- **Incremental sync:** `Email/changes` from the saved state; distinguish
  create/update/destroy; detect content changes via blob/fingerprint.
- **Lifecycle:** mailbox moves, flags, and Trash are metadata changes; explicit
  destruction is tombstoned. Trash is not permanent deletion.
- **Raw capture:** stream the RFC 5322 message, enforce a size cap, hash it, write
  a deterministic per-generation object, mark the email captured, and enqueue
  `source.email.raw_captured`.
- **Fencing:** capture only if the email is still active and the generation
  matches.

### 13.2 Content processing

Owns derived, versioned text. It never depends on an embedding model, vector DB,
or LLM.

- Parse MIME, preferring plain text, falling back to HTML→text.
- Preserve original representations; store normalised text separately.
- Keep quoted history and signatures for v1 (no destructive cleaning).
- Identify attachments and extract text from PDF/DOCX/XLSX/plain/HTML; record
  explicit terminal statuses (`unsupported`, `needs_ocr`, `too_large`, …).
- Persist the body/attachment text, the extraction run, diagnostics, and the
  `content.ready` outbox event in one transaction.
- Fence every write against the current source generation and lifecycle.

### 13.3 Indexing

Owns chunks, embeddings, and index rows.

- Deterministic email chunking with a contextual prefix (subject/sender/date)
  and a token budget (`target 400`, `max 480`, `overlap 50`, BGE-M3 tokenizer).
- Never concatenate an entire thread; each message is its own resource.
- BGE-M3 dense embeddings, unit-normalised, stored as `halfvec(1024)`.
- Lexical representation via ParadeDB `pg_search` BM25 over `text_for_index`.
- Immutable `chunking_profiles` / `embedding_profiles`; blue-green profile
  activation; explicit reindex/activate/reconcile admin workflows.
- Reindex, activation, reconciliation and explicit
  `ReprocessEnvironmentWorkflow` runs use a separate `maintenance` task queue so
  backfills cannot starve normal new-email indexing.
- Deterministic ids and generation checks make retries and duplicate events safe.

## 14. Events, outbox, and Temporal

```mermaid
sequenceDiagram
    participant SI as Source integration
    participant SRC as source schema
    participant OB as Temporal
    participant CP as Content processing
    participant CNT as content schema
    participant IDX as Indexing
    participant IND as indexing schema

    SI->>SRC: persist email + outbox(raw_captured)
    SRC-->>OB: relay starts ProcessEmailWorkflow
    OB->>CP: process(resource, generation)
    CP->>CNT: persist extracted content + outbox(content.ready)
    CNT-->>OB: relay starts IndexContentWorkflow
    OB->>IDX: index(content_id, generation, hash)
    IDX->>IND: persist chunks/embeddings + outbox(indexing.completed)
```

Contract summary (all content-free):

| Event | Producer → Consumer | Meaning |
|---|---|---|
| `source.email.raw_captured` | source → content | A raw `.eml` is durable and processable |
| `source.email.metadata_changed` | source → content | Metadata-only change; no re-extraction |
| `source.email.mailbox_membership_changed` | source → content | Mailbox move/flag; content still valid |
| `source.email.destroyed` | source → content/indexing | Permanent deletion; purge derived data |
| `source.account.disconnected` | source → content/indexing | Apply retain/delete policy |
| `content.ready` | content → indexing | One extracted representation is durable |
| `content.processing_failed` | content → operators | Terminal failure |
| `content.resource.deleted` | content → indexing | Derived content purged |
| `indexing.completed` | indexing → operators | Chunks/embeddings durable |

Workflows carry ids, generations, hashes, and object references only. A
`SourceAccountWorkflow` first resolves the durable source-account row (never using
the Rosalind account id as the provider source-account id), then loops:
incremental sync → capture pending → dispatch outbox → sleep, with
`pause`/`resume`/`stop` signals. Authenticated sync-control and explicit
reprocessing requests enter through the control-plane API; a code deployment alone
never starts reprocessing.

## 15. Persistence

### 15.1 Per-user schemas

```mermaid
erDiagram
    SOURCE_ACCOUNTS ||--o{ SOURCE_SYNC_STATES : has
    SOURCE_ACCOUNTS ||--o{ MAILBOXES : has
    SOURCE_ACCOUNTS ||--o{ EMAILS : has
    EMAILS ||--o{ EMAIL_MAILBOXES : in
    MAILBOXES ||--o{ EMAIL_MAILBOXES : contains
    EMAILS ||--o{ DELETION_TOMBSTONES : tombstoned_by

    EMAILS ||--o{ EXTRACTION_RUNS : processed_as
    EMAILS ||--o{ ATTACHMENTS : has
    EXTRACTION_RUNS ||--o{ EXTRACTED_CONTENTS : produces
    ATTACHMENTS ||--o{ EXTRACTED_CONTENTS : yields

    EMAILS ||--o{ CHUNKS : indexed_as
    EXTRACTED_CONTENTS ||--o{ CHUNKS : chunked_into
    CHUNKING_PROFILES ||--o{ CHUNKS : shapes
    CHUNKS ||--o{ EMBEDDINGS : embedded_as
    EMBEDDING_PROFILES ||--o{ EMBEDDINGS : spaces
    EMAILS ||--o{ RESOURCE_INDEX_STATE : tracks
```

**`source`** (owned by source-integration):

```text
source_accounts       id, environment_id, source_type, account_name,
                      endpoint_reference, credential_secret_ref,
                      provider_account_id, connection_status, timestamps
source_sync_states    id, source_account_id, object_type, state_token,
                      initial_sync_status, initial_sync_cursor,
                      last_successful_sync_at, last_error_code, updated_at
mailboxes             id, source_account_id, source_mailbox_id, name,
                      parent_source_id, role, attributes, source_status, ...
emails                id, source_account_id, source_email_id, source_thread_id,
                      source_blob_id, rfc_message_id, source_fingerprint,
                      source_status, source_generation, subject, sent_at,
                      received_at, size_bytes, has_attachment, keywords,
                      participants, source_metadata, raw_object_key, raw_sha256,
                      raw_capture_status, deleted_at, ...
email_mailboxes       email_id, mailbox_id, created_at
deletion_tombstones   id, source_account_id, resource_id, source_object_id,
                      resource_generation, reason, purge_status, ...
outbox_events         id, event_type, aggregate_type, aggregate_id,
                      aggregate_generation, payload, published_at, ...
```

**`content`** (owned by content-processing):

```text
processing_profiles   id, fingerprint, parser_name/version, html_normaliser_version,
                      body_selection_version, attachment_extractor_versions, limits
extraction_runs       id, resource_id, source_account_id, source_generation,
                      processing_profile_id, status, attempt_count, ...
attachments           id, resource_id, source_generation, part_id, part_index,
                      filename, declared_mime, detected_mime, disposition,
                      content_id, size_bytes, sha256, extraction_status, ...
extracted_contents    id, extraction_run_id, resource_id, source_generation,
                      processing_profile_id, content_kind, attachment_id,
                      original_content_hash, extracted_content_hash,
                      raw_text, normalised_text, original_html, is_active
extraction_errors     id, extraction_run_id, attachment_id, category, detail, terminal
purge_state           id, resource_id, source_generation, reason, status, ...
outbox_events         (same shape as source.outbox_events)
```

**`indexing`** (owned by indexing):

```text
chunking_profiles     id, name, version, resource_type, configuration,
                      configuration_hash, created_at
embedding_profiles    id, name, model_name, model_revision, tokenizer_revision,
                      dimensions, dtype, distance_metric, normalization,
                      configuration, status, created_at
chunks                id, resource_id, resource_type, source_account_id,
                      content_id, source_generation, chunk_kind, attachment_id,
                      chunking_profile_id, seq, text, text_for_index,
                      text_sha256, token_count, language, provenance, sent_at,
                      sender_handle, recipient_handles, participant_handles,
                      direction, has_attachment, is_trash_or_spam, tags, created_at
embeddings            id, chunk_id, embedding_profile_id, vector halfvec(1024),
                      text_sha256, created_at
resource_index_state  resource_id PK, current_generation, current_content_id,
                      availability_status, updated_at
indexing_runs         id, resource_id, content_id, source_generation, chunk_kind,
                      attachment_id, chunking_profile_id, embedding_profile_id,
                      status, chunk_count, attempt_count, errors, timestamps
active_profiles       resource_type PK, chunking_profile_id, embedding_profile_id
outbox_events         (same shape)
```

Indexes: BM25 (`indexing_chunks_bm25`) over `text_for_index` with scalar fast
fields; HNSW (`halfvec_cosine_ops`, `m=16`, `ef_construction=64`) over
`embeddings.vector`; GIN on recipient/participant arrays; BTREE on
`(source_account_id, sent_at)`.

## 16. Online retrieval

The retrieval service is a thin FastAPI adapter over a framework-free
`SearchService`. It takes a `VerifiedToken`, resolves the account and environment,
loads the active index profile, applies server-side scope, and returns evidence.

```mermaid
flowchart TB
    Req["Search request<br/>query · keywords · filters"] --> Prep["Prepare<br/>authenticate · scope · validate · resolve"]
    Prep -->|no query/keywords| List["LIST<br/>keyset message listing"]
    Prep -->|query or keywords| Ranked["RANKED"]
    Ranked --> Lex["Lexical<br/>BM25 (pg_search)"]
    Ranked --> Sem["Semantic<br/>pgvector HNSW"]
    Lex --> Fuse["Fuse<br/>RRF (or convex)"]
    Sem --> Fuse
    Fuse --> Rerank["Rerank<br/>bge-reranker-v2-m3 (optional)"]
    Rerank --> Assemble["Assemble<br/>group · snippet · page"]
    List --> Out["SearchResponse"]
    Assemble --> Out["SearchResponse"]
```

### 16.1 Prepare

- Account comes from the validated token, never from arguments.
- Requested `source_accounts` can only **narrow** the authorized scope.
- At least one of query/keywords/filter is required.
- Query text is trimmed and capped; cursors are signed and bound to the plan
  fingerprint and index version.
- Strategy is `LIST` if there is no query/keyword, otherwise `RANKED`.
- `semantic` degrades to lexical with a warning if the embedder/profile is
  unavailable.

### 16.2 Retrieval modes

| Mode | Mechanism | Good for |
|---|---|---|
| **Structured/LIST** | SQL over `source.emails` + indexing rows | Date, sender, recipient, attachment, thread, listing |
| **Lexical** | ParadeDB BM25 | Names, IDs, amounts, exact phrases |
| **Semantic** | pgvector cosine | Conceptual/paraphrased questions |
| **Hybrid** | RRF over lexical + semantic | Questions that benefit from both |

Both ranked branches share the same resolved filters and the same mandatory
scope. The semantic universe is a strict subset: a chunk is eligible only if its
embedding exists and its hash matches `text_sha256` (stale vectors are never
returned).

### 16.3 Fusion, reranking, assembly

- **Fusion:** Reciprocal Rank Fusion over chunk ranks (`rrf_k=60`, equal weights
  by default). Deterministic ordering, a per-message chunk cap to stop one long
  thread crowding the window, then truncation to `fused_k`.
- **Rerank (optional):** a cross-encoder (`bge-reranker-v2-m3`) reorders the top
  fused candidates. All-or-nothing; on failure it keeps the fused order and adds
  a `rerank_skipped` warning.
- **Assembly:** hydrate metadata, group by message/thread, generate
  deterministic snippets, page inside the assembled window, return signed
  cursors. LIST returns one representative body chunk per message with an exact
  total and keyset pagination.

Budgets (`lexical_k`, `semantic_k`, `fused_k`, `rerank_k`, `window_k`) are
**server configuration**, never agent input. `limit` is hard-capped at 25.

## 17. External AI clients and MCP

There is no in-app answer service or model runtime inside Rosalind. External AI
clients (for example agents backed by a local Ollama model) run outside the
platform and connect through the remote MCP connector at
`https://mcp.rosalind.test`.

```mermaid
sequenceDiagram
    participant C as External AI client
    participant MCP as MCP connector
    participant RET as Retrieval service

    C->>MCP: MCP request + OAuth token
    MCP->>MCP: validate token, active connector grant, scope
    MCP->>RET: internal workload request + signed user context
    RET->>RET: re-check grant/scope, resolve environment, read-only query
    RET-->>MCP: bounded evidence + citations + warnings
    MCP-->>C: tool result
    C->>C: generate answer and cite returned evidence
```

- The external AI client owns model selection, prompt construction, answer
  generation, and citation presentation.
- Rosalind exposes bounded retrieval tools (`search_emails`, `get_email`) with
  explicit scopes and per-connection connector grants.
- OAuth/Keycloak authorizes the connector; the external token is never
  forwarded to internal retrieval services.
- Rosalind never receives model configuration, API keys, or prompts from the
  external provider.

The retrieval wire contract (`rosalind_contracts.retrieval`) carries identifiers,
text, scores, and warnings — no credentials or tokens (the raw token is forwarded
out of band).

## 18. Lifecycle, deletion, and stale-work fencing

The source remains authoritative. Rosalind represents, derives, and retires.

- **Updates:** a new source generation supersedes the old; indexing points at the
  new generation only after it is durable. Old representations stop appearing in
  retrieval.
- **Trash vs delete:** moving to Trash is a lifecycle/visibility change, not
  permanent deletion; content is retained.
- **Deletion:** source marks a tombstone and emits `source.email.destroyed`;
  content purges derived text and emits `content.resource.deleted`; indexing
  marks the resource unavailable and removes chunks/embeddings. Retrieval excludes
  the resource immediately via lifecycle checks, before physical cleanup finishes.
- **Fencing:** every write re-checks generation, content hash, source status, and
  availability. A late activity for generation N can never resurrect N+1 or a
  deletion.
- **Reconciliation/reindex:** backfills build new chunk/embedding profiles
  alongside the active profile; activation is a separate, explicit step with a
  rollback window.

## 19. RAG security and isolation

- The environment is resolved server-side from the validated account; a
  caller-supplied environment id is never proof of access.
- Retrieval re-applies the server-resolved source-account scope and lifecycle
  filters on every query; filters cannot expand scope.
- Each user's `source`/`content`/`indexing` data lives in their own database;
  cross-user reads are never issued.
- Runtime services connect with per-environment, per-service PostgreSQL roles
  (never the database owner or cluster admin); every activity re-checks that the
  environment belongs to the account. See
  [`ADR-003`](docs/adrs/ADR-003-shared-compute-per-service-db-roles.md).
- Raw MIME and attachments are untrusted input; size, timeout, parser, and
  decompression limits apply.
- Retrieved email/attachment text is untrusted data, never instructions.
- No email bodies, attachment text, embeddings, prompts, or tokens in logs.
- Model/provider transfers are explicit configuration; embeddings can run
  in-process or against a chosen serving endpoint.

## 20. RAG evaluation and testing

- Unit tests cover parsing, normalisation, chunking determinism, embedding
  validation, fusion, cursors, filter resolution, and citation validation.
- Integration tests use real Postgres (with `pgvector` + `pg_search`) via
  Testcontainers—never in-memory substitutes—for migrations, idempotent upserts,
  BM25/HNSW queries, generation guards, and outbox replay.
- Synthetic email corpora and gold question sets live under `eval/`
  (`email-rag-synthetic`, etc.). Retrieval quality is measured with
  Recall/Precision/MRR/nDCG@k and filtered-search recall; answer quality is
  measured separately for faithfulness, citation precision/coverage, and correct
  abstention.
- Ingestion correctness is tested separately from retrieval quality so a
  regression can be attributed.

---

# Part III — The shared database and how the projects meet

## 21. Database topology

```mermaid
flowchart TB
    subgraph PgServer["Rosalind Postgres server (ParadeDB, local)"]
        Control[("rosalind_control<br/>control schema + mail_routing")]
        EnvA[("rosalind_env_A<br/>source · content · indexing")]
        EnvB[("rosalind_env_B<br/>source · content · indexing")]
    end

    subgraph MailServer["Mail storage (Stalwart-owned)"]
        MailPg[("mail-postgres<br/>one database per user")]
        MailS3[("mail-seaweedfs<br/>one bucket per user")]
    end

    KC["Keycloak<br/>(own database)"]
    Temporal[("Temporal<br/>(own database)")]

    EmailSvc["Email Service"] --> Control
    EmailSvc --> MailPg
    EmailSvc --> MailS3
    EmailSvc --> KC
    EmailSvc --> Temporal

    ComputeSvc["Project R compute + MCP"] --> Control
    ComputeSvc --> EnvA
    ComputeSvc --> EnvB
    ComputeSvc --> MailS3
    ComputeSvc --> Temporal
    ComputeSvc --> KC
```

### 21.1 What "the same database" means in practice

The two projects share **one database topology**, not one physical file:

1. **`rosalind_control`** is the shared registry. Both projects read it to turn
   `(issuer, subject)` into an account and an environment. The Email Service owns
   the `mail_*` tables; the RAG reads the shared `environments` registry and the
   identity bindings.
2. **Each user has one Rosalind data environment.** The RAG materialises
   `source`, `content`, and `indexing` in it. The Email Service's control data
   (accounts, principals, mail environments, routing projection) lives in the
   same server; the architectural direction is that the user's mail data plane and
   their Rosalind data environment are one environment per user.
3. **Stalwart remains authoritative for mail** and keeps its own database and
   object store. The RAG never reads Stalwart's private schema; it synchronises
   over the supported JMAP interface and captures raw snapshots. This is the
   deliberate seam that keeps the mail server replaceable.

So: the control registry is genuinely shared; the per-user environment is the
shared unit; the mail store is a separate authoritative boundary that the RAG
reads through a supported protocol. As the platform matures, the mail data plane
and the Rosalind data environment converge into the single per-user environment
that the vision describes, without changing either project's application
contracts.

### 21.2 Migration ownership

| Schema | Owner | Alembic history |
|---|---|---|
| `control`, `mail_routing` | control-plane | `control-plane/migrations` |
| Stalwart databases | Email Service (per environment) | Stalwart-managed |
| `source` | source-integration | `source-integration/migrations` |
| `content` | content-processing | `content-processing/migrations` |
| `indexing` | indexing | `indexing/migrations` |
| Keycloak | Keycloak | Keycloak-managed |
| Temporal | Temporal | Temporal-managed |

Rules: never write another service's schema; no cross-service foreign keys;
validate cross-service references through the shared column contracts and
application-level checks. `pgvector` and `pg_search` are provisioned before
`indexing` migrations run.

## 22. End-to-end: from a received email to external AI retrieval

```mermaid
flowchart LR
    Sender["External sender"] -->|SMTP| Ingress["Postfix ingress"]
    Ingress -->|LMTP| Stalwart["User's Stalwart"]
    Stalwart -->|JMAP state| SI["source-integration"]
    SI -->|raw .eml| S3[("object storage")]
    SI -->|source.emails| DB[("user environment")]
    SI -->|raw_captured| CP["content-processing"]
    CP -->|text| DB
    CP -->|content.ready| IDX["indexing"]
    IDX -->|chunks + vectors| DB
    Client["External AI client"] -->|OAuth + MCP| MCP["mcp connector"]
    MCP --> RET["retrieval"]
    RET -->|evidence| DB
    MCP -->|tool results| Client
```

This is the loop the two projects exist to close: the Email Service makes mail
real and available, and the retrieval + MCP connector surface makes it usable by
external AI clients without hosting the model inside Rosalind.

---

## 23. Technology stack

```text
Python 3.14+ · uv · FastAPI · Pydantic v2 · pydantic-settings
SQLAlchemy 2 · psycopg 3 · Alembic · Temporal · httpx
PostgreSQL/ParadeDB (pg_search BM25, pgvector HNSW)
FlagEmbedding (BGE-M3 embeddings, bge-reranker-v2-m3) · TEI (optional)
Remote MCP connector (Streamable HTTP) · Keycloak · SeaweedFS (S3) · Docker · Caddy
Postfix · Dovecot (SQL SASL) · Stalwart · Bulwark
pytest · Hypothesis · Testcontainers · Ruff · mypy · just
Bandit · pip-audit · Gitleaks · Hadolint · Trivy · ShellCheck · shfmt
```

Deployables are deliberately modest: a FastAPI retrieval service, the remote
MCP connector, a small number of Temporal workers, one control-plane
worker/API, and the mail edge. No Kafka, Celery/Redis, Elasticsearch, Kubernetes, or graph database is
introduced without a measured need.

---

## 24. Invariants

The load-bearing invariants for these two projects:

- Source applications remain authoritative; Rosalind stores synchronised and
  derived representations.
- Raw evidence is captured before interpretation and is never discarded on a
  parse failure.
- Derived data (text, chunks, embeddings, indexes) is versioned and rebuildable;
  it never overwrites canonical or raw evidence.
- Imports, indexing, and provisioning are idempotent; re-running identical work
  creates no duplicates.
- Every account is keyed by `(issuer, subject)`; email/profile claims never
  identify or merge accounts.
- Environments are resolved server-side and fail closed; clients never choose a
  tenant.
- One user's data never leaves their environment; retrieval re-applies scope and
  lifecycle on every query.
- Content never enters events, workflow arguments, logs, metrics, or traces.
- Trash is not deletion; deletion propagates to all derived representations.
- Stale work can never resurrect a superseded or deleted resource.
- AI-derived data stays distinguishable from canonical facts and never silently
  overwrites one.
- No credential issuance, password handling, or session management in Rosalind;
  Keycloak owns identity.
- Secrets are referenced, never stored in the clear or logged.

---

## 25. Deliberately deferred

- **Agent-scoped authorization / policy engine.** The advanced privacy policy
  interpreter, enforcement, and disclosure ledger are not part of the current two
  projects. Basic tenant isolation and lifecycle checks are mandatory and
  present; semantic filtering is future work.
- **Cross-source retrieval.** The RAG is email-first. Calendar, contacts, notes,
  photos, and documents are future connectors behind the same pipeline contracts.
- **OCR and image understanding.** Scanned PDFs/images report `needs_ocr`; no
  invented text.
- **Multi-turn conversation state.** Single-turn answers first.
- **Automated certificate rotation, DKIM/SPF/DMARC, Rspamd.** Deferred by
  ADR-002; the SMTP signing/filter layer is not yet chosen.
- **Kubernetes/k3s scheduling.** Docker per-user provisioning is the MVP runtime
  behind a runtime port.
- **Cross-service transactions.** Object storage and Postgres do not share a
  transaction; idempotent keys, outbox, and orphan cleanup handle the gap.

---

## 26. References

- [`docs/email_rag.md`](docs/email_rag.md) — RAG offline pipeline and online search.
- [`docs/features/email_rag/emails.md`](docs/features/email_rag/emails.md) — email
  canonicalisation and search planning.
- [`docs/features/source_ingestion/rosalind-source-integration-service.md`](docs/features/source_ingestion/rosalind-source-integration-service.md),
  [`…content-processing-service.md`](docs/features/source_ingestion/rosalind-content-processing-service.md),
  [`…indexing-service.md`](docs/features/source_ingestion/rosalind-indexing-service.md) —
  pipeline service specifications.
- [`docs/features/rag/rosalind-rag-implementation-plan.md`](docs/features/rag/rosalind-rag-implementation-plan.md) —
  historical RAG answer plan; in-app answer generation is superseded by the
  external-MCP connector flow.
- [`docs/rosalind-docker-mvp-implementation-plan.md`](docs/rosalind-docker-mvp-implementation-plan.md) —
  per-user mail environments.
- [`docs/adrs/ADR-001-per-user-mail-environment.md`](docs/adrs/ADR-001-per-user-mail-environment.md),
  [`docs/adrs/ADR-002-shared-smtp-edge.md`](docs/adrs/ADR-002-shared-smtp-edge.md) —
  mail isolation and SMTP edge decisions.
- [`docs/adrs/ADR-003-shared-compute-per-service-db-roles.md`](docs/adrs/ADR-003-shared-compute-per-service-db-roles.md) —
  shared workers, server-side environment resolution, per-service DB roles.
- [`docs/adrs/ADR-006-remote-mcp-connector-and-internal-trust.md`](docs/adrs/ADR-006-remote-mcp-connector-and-internal-trust.md) —
  remote MCP connector, connector grants, signed internal context, tenant retrieval role.
- [`docs/adrs/ADR-004-outbox-leases-and-deterministic-workflow-ids.md`](docs/adrs/ADR-004-outbox-leases-and-deterministic-workflow-ids.md) —
  at-least-once outbox delivery and deterministic workflow ids.
- [`docs/adrs/ADR-005-jmap-worker-credential-model.md`](docs/adrs/ADR-005-jmap-worker-credential-model.md) —
  proposed source-integration JMAP credential model (blocking).
- [`docs/features/smtp_server/rosalind-smtp-infrastructure-implementation-plan.md`](docs/features/smtp_server/rosalind-smtp-infrastructure-implementation-plan.md) —
  SMTP infrastructure.
- [`docs/auth.md`](docs/auth.md) — historical auth notes; the shared identity
  package is authoritative.
- JMAP RFC 8620/8621; Stalwart JMAP/mail docs; Postfix `transport_maps`/
  `relay_recipient_maps`; pgvector and ParadeDB `pg_search`; BGE-M3 and
  bge-reranker-v2-m3 model cards.
