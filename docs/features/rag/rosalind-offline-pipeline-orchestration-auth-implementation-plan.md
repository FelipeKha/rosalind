# Rosalind — Offline Pipeline Orchestration and Authentication Implementation Plan

**Status:** Proposed implementation plan  
**Scope:** Orchestration, identity propagation, service authentication, environment resolution, and operational hardening for the existing offline RAG pipeline.

## 1. Objective

Connect the existing offline pipeline into a production-oriented, asynchronous, multi-tenant processing system.

The pipeline stages already exist:

1. **Source integration** — synchronises Stalwart through JMAP, captures raw messages, and persists canonical source records.
2. **Content processing** — parses raw messages, normalises bodies, extracts attachment text, and persists derived content.
3. **Indexing** — chunks persisted content, generates embeddings and lexical representations, and persists index data.

This work does **not** redesign or reimplement those stages. It adds the orchestration and security mechanisms needed to run them reliably for every user's isolated data environment.

The target architecture is:

- Shared worker infrastructure processes work for all users.
- Every operation is explicitly scoped to one Rosalind account and one source account/resource.
- The user's environment is resolved server-side from the trusted control registry.
- Workers authenticate as services; they do not impersonate users or persist user JWTs in workflow state.
- Each pipeline stage uses its own least-privilege database credentials.
- Durable events and idempotent workflows provide at-least-once dispatch with effectively-once business outcomes.
- Pipeline reprocessing is explicit and profile-version-driven; deploying new code does not automatically reprocess all data.

## 2. Existing architecture and assumptions

The implementation should preserve the current architectural boundaries and conventions documented in `DESIGN.md`:

- Keycloak is the authentication authority.
- `(issuer, subject)` maps to a Rosalind `account_id` through the control registry.
- `control.environments` maps an account to its personal data environment and stores a secret reference, not plaintext credentials.
- Each user's `source`, `content`, and `indexing` schemas live in that user's own PostgreSQL database.
- Raw email snapshots and binary attachments live in that user's object-storage bucket.
- The source application remains authoritative; Stalwart is accessed through JMAP, not through its private database schema.
- Each service owns its schema and migrations. There are no cross-service foreign keys.
- Outbox records are committed in the same transaction as the data change they announce.
- Temporal workflow arguments and events contain identifiers, hashes, counts, and references only — never personal content, credentials, or tokens.

### 2.1 Assumptions to verify during implementation

Before coding, confirm these against the current repository:

- Temporal is already part of the local/development stack and worker bootstrap conventions exist.
- The three pipeline packages expose application-level use cases that can be invoked without HTTP calls between workers.
- The database schemas and outbox tables described in the design are implemented.
- Source account records contain the endpoint and secret references required by the JMAP connector.
- The environment registry contains the database, object-storage, and lifecycle metadata needed by the resolver.

If a listed capability is missing, implement only the minimal supporting adapter/interface required for orchestration. Do not expand this task into a redesign of the underlying pipeline.

## 3. Scope and non-goals

### In scope

- Temporal workflow and activity definitions.
- Task queue and worker deployment boundaries.
- Starting workflows from durable outbox events.
- User identity resolution at authenticated API boundaries.
- Workload/service authentication for workers.
- Per-user environment and secret resolution.
- Per-service, per-environment database access.
- Workflow idempotency, retry policies, cancellation, and generation fencing.
- Explicit backfill/reprocessing orchestration.
- Reconciliation, observability, and end-to-end tests for multi-tenant execution.

### Out of scope

- Rewriting JMAP synchronisation or source canonicalisation.
- Rewriting MIME parsing, attachment extraction, chunking, embedding, BM25, or vector search.
- Designing the online retrieval request path.
- Replacing Temporal or introducing Kafka, Celery, Redis, or another broker.
- Deploying one pipeline instance per user.
- Introducing Kubernetes solely for this work.
- Implementing advanced agent-scoped disclosure policies or a general policy engine.

## 4. Target architecture

```mermaid
flowchart TB
    User["User / client"] -->|Keycloak JWT| API["Authenticated API"]
    API --> Auth["Token verification + account resolution"]
    Auth --> Registry[("Control registry")]
    API -->|authorized operation| Temporal["Temporal"]

    subgraph SharedCompute["Shared offline compute plane"]
      SourceWorker["Source integration workers"]
      ContentWorker["Content processing workers"]
      IndexWorker["Indexing workers"]
      BackfillWorker["Reprocessing workers"]
      Resolver["Environment resolver"]
      SecretProvider["Secret provider"]
    end

    Temporal --> SourceWorker
    Temporal --> ContentWorker
    Temporal --> IndexWorker
    Temporal --> BackfillWorker

    SourceWorker --> Resolver
    ContentWorker --> Resolver
    IndexWorker --> Resolver
    BackfillWorker --> Resolver
    Resolver --> Registry
    Resolver --> SecretProvider

    Resolver --> DBs[("User-isolated PostgreSQL databases")]
    Resolver --> Buckets[("User-isolated object-storage buckets")]
    SourceWorker -->|JMAP| Stalwart["User's Stalwart instance"]
```

### 4.1 Key rule

**Shared compute must never mean shared personal-data access.** A worker receives a trusted account/resource identity, resolves that account's environment, obtains credentials scoped to the required service and environment, and accesses only that environment.

The client must never select the database, cluster, endpoint, bucket, or credentials. Client-supplied environment identifiers, if accepted for diagnostic or narrowing purposes, must be checked against the account resolved from the verified token and must never expand access.

## 5. Authentication and authorization model

Authentication and authorization happen at different boundaries. Do not carry a user's access token through asynchronous workflow execution.

### 5.1 User-to-API authentication

For user-initiated operations (for example, starting or pausing a sync, requesting a reprocess, or checking status):

1. Validate the Keycloak JWT locally using the configured issuer, audience, JWKS, signature, expiry, and relevant token claims.
2. Resolve `(issuer, subject)` to the Rosalind `account_id` using the shared identity package and control registry.
3. Check that the account is active.
4. Authorize the requested operation for that account.
5. Resolve any source-account references from the authenticated account's environment; do not trust an account ID or environment ID supplied by the caller.
6. Start or signal the appropriate Temporal workflow using server-derived identifiers.

The API must not pass the raw JWT, refresh token, JMAP credential, database credential, or secret value to Temporal.

### 5.2 Worker-to-infrastructure authentication

Workers authenticate as workload identities, not as users.

Use the deployment's workload identity mechanism for service-to-service access (for example, mTLS/service certificates or an equivalent cloud workload identity). Do not use shared static credentials embedded in images or environment files where a workload identity is available.

Each worker identity should have only the permissions it needs:

| Workload | Required capabilities |
|---|---|
| Source integration | Resolve an environment; retrieve the source account's JMAP secret; access the relevant user's `source` database role; access that user's object-storage prefix/bucket; start downstream workflows or publish source outbox events. |
| Content processing | Resolve an environment; read raw objects; read required `source` records; write `content`; publish content outbox events. |
| Indexing | Resolve an environment; read `source` and `content`; write `indexing`; publish indexing outbox events. |
| Reprocessing/orchestration | Start and monitor workflows; enumerate eligible resources through narrowly scoped application APIs. It should not receive unrestricted direct access to personal content. |

Temporal credentials should be available only to the workflow starters and workers that need them. Protect the Temporal frontend and namespace with the strongest authentication/authorization supported by the deployment. Restrict network access to trusted services.

### 5.3 Environment resolution

Introduce or complete a shared application-facing abstraction, implemented by an outbound adapter:

```python
class UserEnvironmentResolver(Protocol):
    async def resolve_for_account(
        self,
        account_id: UUID,
        *,
        required_status: EnvironmentStatus = EnvironmentStatus.ACTIVE,
    ) -> UserEnvironment:
        ...
```

The resolver must:

- Read the account and environment mapping from the control registry.
- Verify account status and environment lifecycle status.
- Fail closed for missing, ambiguous, suspended, migrating, deleting, deleted, or unavailable environments.
- Resolve the PostgreSQL cluster/database and object-storage location from trusted registry data.
- Resolve secret references through a `SecretProvider`; never return or log plaintext secrets unnecessarily.
- Verify that the environment belongs to the requested account.
- Avoid default-environment fallbacks.

Resolve the environment inside **activities**, not in workflow code. Temporal workflow code must remain deterministic and must not perform database, network, secret-manager, filesystem, or model-provider I/O.

### 5.4 Database credentials and least privilege

Use distinct runtime roles for each service and each user environment. The exact provisioning model can vary, but the effective permissions must remain isolated per database.

| Role | Permissions |
|---|---|
| `source_integration` | Read/write the `source` schema and required outbox records. No access to `content` or `indexing` unless explicitly required by an existing use case. |
| `content_processing` | Read the minimum required `source` objects; read/write `content`; write its outbox records. |
| `indexing` | Read `source` and `content`; read/write `indexing`; write its outbox records. |
| `reconciliation` | Prefer application-level, read-only status operations. Avoid a general-purpose cross-user database login. |
| `schema_migrator` | DDL/migration permissions only; never used by runtime workers. |

A runtime worker must not use a database owner, superuser, or one credential that can connect to every user's database. If the current database provisioning model cannot yet issue per-environment/per-service credentials, implement that as a prerequisite rather than compensating with application-only tenant checks.

### 5.5 JMAP and object-storage credentials

- Source integration retrieves the JMAP credential using the source account's `credential_secret_ref` after resolving the account's environment.
- JMAP credentials are used only by source-integration activities and are never included in workflow inputs, histories, logs, or event payloads.
- Raw message and attachment access is scoped to the user's bucket/prefix. Prefer workload identity plus per-bucket policy where supported; otherwise resolve narrowly scoped credentials through secret references.
- Credential rotation must invalidate any cached client/session that uses the previous credential version.

## 6. Workflow and activity design

Keep orchestration explicit and stage-specific. Do not build a generic pipeline engine at this stage.

### 6.1 Task queues

Use separate Temporal task queues so stages can scale independently:

| Task queue | Worker responsibility | Scaling characteristic |
|---|---|---|
| `source-jmap-io` | JMAP sync, source capture, source outbox dispatch | Network I/O and provider rate limits |
| `content-processing` | MIME parsing and attachment extraction | CPU, memory, parser limits |
| `indexing` | Chunking, embedding, and index persistence | CPU/GPU and model-serving capacity |
| `maintenance` | Reprocessing, reconciliation, and controlled backfills | Low-priority, rate-limited work |

The queues are shared across users. They are not tenant queues. Workers obtain tenant context from validated workflow inputs and resolve the environment at activity execution time.

### 6.2 `SourceAccountWorkflow`

**Purpose:** Maintain one source synchronisation lifecycle for a user's source account.

**Workflow identity:** deterministic, for example `source-account:{source_account_id}`. Enforce one active workflow per source account through Temporal workflow ID conflict/reuse policies.

**Inputs:**

- `account_id`
- `source_account_id`
- contract/schema version

Do not include credentials, user JWTs, email content, or a client-selected database location.

**Responsibilities:**

1. Validate workflow input shape and account/source-account association through an activity.
2. Run an incremental JMAP sync cycle.
3. Capture pending raw messages and persist source records/outbox rows using the existing source-integration application service.
4. Dispatch pending source outbox events to downstream workflows.
5. Repeat according to the existing sync cadence or wait for a signal/timer.
6. Support pause, resume, and stop signals.
7. Use Continue-As-New for long-lived executions before history becomes unbounded.

The workflow should not hold a database connection or secret for its entire lifetime. Each activity resolves the current environment and obtains short-lived resources.

### 6.3 `ProcessEmailWorkflow`

**Purpose:** Process one captured email generation using the existing content-processing implementation.

**Workflow identity:** deterministic and generation/profile-specific, for example:

`process-email:{source_account_id}:{resource_id}:{source_generation}:{processing_profile_id}`

**Inputs:**

- `account_id`
- `source_account_id`
- `resource_id`
- `source_generation`
- `raw_object_reference` or the stable raw-object key/reference already used by the source contract
- `processing_profile_id`
- contract/schema version

**Responsibilities:**

1. Resolve and validate the user's environment in an activity.
2. Confirm the source account and resource belong to that environment.
3. Check that the resource is active and the supplied generation is current.
4. Invoke the existing content-processing use case.
5. Persist extraction results and the `content.ready` outbox event atomically.
6. Ensure the downstream indexing operation is dispatched through the content outbox mechanism.
7. Record terminal or retryable outcome using the existing processing state model.

Do not put raw email bytes or extracted text in Temporal workflow/activity arguments or results. Activities should return small status objects containing IDs, hashes, counts, and error categories only.

### 6.4 `IndexContentWorkflow`

**Purpose:** Build the searchable representation for one resource/content generation.

**Workflow identity:** deterministic and profile-specific, for example:

`index-content:{source_account_id}:{resource_id}:{source_generation}:{content_id}:{chunking_profile_id}:{embedding_profile_id}`

**Inputs:**

- `account_id`
- `source_account_id`
- `resource_id`
- `source_generation`
- `content_id`
- `content_hash`
- `chunking_profile_id`
- `embedding_profile_id`
- contract/schema version

**Responsibilities:**

1. Resolve and validate the user's environment in an activity.
2. Verify that the source generation and content hash are still current.
3. Invoke the existing indexing use case.
4. Persist chunks, lexical rows, embeddings, indexing-run state, and completion event using existing application services.
5. Confirm that the profile/generation is eligible for activation according to the existing indexing lifecycle.
6. Return only non-sensitive status metadata.

### 6.5 `ReprocessEnvironmentWorkflow`

**Purpose:** Explicitly backfill existing resources after a processing-profile, chunking-profile, or embedding-profile change.

**Workflow identity:** unique per requested migration, for example `reprocess:{environment_id}:{migration_id}`. The environment ID is internal metadata, not client proof of access.

**Inputs:**

- `account_id` (resolved/authorized by the initiating API or trusted control-plane operation)
- `migration_id`
- optional source-account scope
- target processing profile, chunking profile, and/or embedding profile IDs
- explicit reprocessing reason/version

**Responsibilities:**

1. Re-resolve and validate the environment.
2. Determine the earliest affected pipeline stage.
3. Enumerate eligible resources in bounded pages using the existing repository/application interfaces.
4. Start the corresponding per-resource workflows with deterministic IDs.
5. Apply per-account concurrency and global backfill rate limits.
6. Track successes, failures, skips, and stale generations.
7. Activate new profiles only after the required work is complete and validation passes.
8. Preserve the previous active profile for rollback until the migration is accepted.

A code deployment alone must never start this workflow. A deliberate profile change or explicit administrative request is required.

## 7. Event dispatch and transactional outbox

### 7.1 Delivery semantics

Assume **at-least-once delivery**. The system must tolerate duplicate outbox publication, duplicate workflow-start attempts, activity retries, and worker restarts.

Do not attempt to create a distributed transaction spanning PostgreSQL and Temporal. Use durable outbox rows, retryable dispatch, deterministic workflow IDs, and idempotent activities.

### 7.2 Source outbox dispatch

The existing source-account sync lifecycle should drain the source outbox for its resolved personal environment:

1. Read a bounded batch of unpublished outbox rows.
2. Claim rows safely so concurrent dispatch attempts do not corrupt state (for example, row locking/lease fields or an equivalent existing mechanism).
3. Validate event schema/version and required identifiers.
4. Start the corresponding downstream workflow using a deterministic workflow ID.
5. Treat an already-started matching workflow as successful duplicate delivery.
6. Mark the outbox row dispatched only after Temporal has accepted the workflow start or the duplicate has been positively identified.
7. Retry transient failures without losing the row.

Do not mark an event dispatched before the Temporal start is confirmed.

### 7.3 Content and indexing outbox dispatch

Apply the same contract to outbox events produced by content-processing and indexing. A producer commits its state change and outbox row in one transaction. A dispatcher operating in the same resolved user environment publishes the event to the next workflow.

Reuse the existing per-environment/per-account dispatch mechanism where possible. Do not introduce a global unscoped process that scans every personal database. If a separate dispatcher is required, it must receive a trusted account/environment assignment, resolve the environment server-side, and use only that environment's least-privilege role.

### 7.4 Event contract

Events should remain content-free. A representative event envelope is:

```json
{
  "event_id": "uuid",
  "event_type": "source.email.raw_captured",
  "schema_version": 1,
  "account_id": "uuid",
  "source_account_id": "uuid",
  "resource_id": "uuid",
  "resource_generation": 3,
  "content_hash": "sha256-or-null",
  "occurred_at": "timestamp"
}
```

The exact fields must follow the existing `rosalind_contracts` definitions. Do not duplicate or fork event schemas inside worker packages.

Never include:

- Email bodies, HTML, raw MIME, or attachment bytes.
- Extracted attachment text.
- Embeddings or full chunk text.
- Passwords, access tokens, database URLs, or secret values.
- Personal content in exception messages or logs.

### 7.5 Idempotency keys

Use stable workflow IDs and database-level uniqueness constraints/keys based on the operation's true inputs.

Recommended identities:

- Source account workflow: `source_account_id`.
- Content processing: `resource_id + source_generation + processing_profile_id`.
- Indexing: `resource_id + source_generation + content_id + chunking_profile_id + embedding_profile_id`.
- Reprocessing: `environment_id + migration_id`.

The existing deterministic chunk IDs, profile references, resource generation, and content hashes should remain the source of idempotency at the persistence layer.

## 8. Activity execution rules

All side effects belong in activities or existing application services invoked by activities.

### 8.1 Activity structure

Each activity that accesses personal data should follow this sequence:

1. Validate the activity input.
2. Authenticate to the control registry using the worker identity.
3. Resolve the account's current environment and lifecycle status.
4. Retrieve only the secrets required for this activity.
5. Create/connect using the activity's service-specific database role.
6. Re-check account/resource ownership, lifecycle, generation, and relevant profile state.
7. Invoke the existing application use case.
8. Commit durable state and outbox rows transactionally.
9. Close/release database and provider resources.
10. Return content-free status metadata.

Do not keep database sessions, credentials, JMAP clients, or object-storage credentials in workflow state.

### 8.2 Retries and error classification

Configure retries by failure class rather than applying unlimited retries to every error.

| Failure | Treatment |
|---|---|
| Network timeout, transient PostgreSQL failure, temporary object-storage failure | Retry with exponential backoff and bounded maximum interval/attempt policy. |
| Temporal/service unavailable | Retry workflow/activity start or dispatch; keep outbox event pending. |
| Environment suspended or not ready | Do not process. Mark/defer according to lifecycle policy; do not fall back to another environment. |
| Account deleted or resource permanently deleted | Non-retryable; execute deletion/purge policy or stop stale work. |
| Invalid event schema or missing required identifiers | Non-retryable; record safe diagnostic metadata and alert. |
| Generation mismatch / stale event | Treat as superseded; no write, no retry loop. |
| Unsupported/too-large attachment | Persist the existing explicit terminal extraction status; do not fail the whole email indefinitely. |
| Invalid credentials / revoked secret | Stop repeated rapid retries, alert, and rely on credential repair/rotation before retry. |

Use Temporal heartbeats for long-running activities, especially attachment extraction, large backfills, and embedding batches. Heartbeat details must contain only safe progress identifiers/counts, never content.

### 8.3 Cancellation and lifecycle

- A suspended environment must stop accepting new work and prevent activities from starting personal-data access.
- In-flight activities must check cancellation and lifecycle before committing.
- Deletion must fence all outstanding work using resource generation/lifecycle checks.
- A stale activity must never resurrect deleted or superseded content.
- Stop/pause signals for source sync must not interrupt a database transaction halfway through commit.

## 9. Concurrency, fairness, and capacity controls

Use shared workers, but prevent one account from monopolising the fleet.

Implement:

- Global worker/task-queue concurrency limits.
- Per-account or per-source-account concurrency limits for resource workflows.
- Bounded batch sizes for outbox dispatch and resource enumeration.
- A lower priority or separate maintenance queue for historical backfills.
- A cap on simultaneous embedding operations per account and globally.
- Provider-specific rate limits for JMAP and model-serving endpoints.
- Database connection pool limits across all worker processes.

New or updated email processing should take priority over historical reprocessing. Do not create a Temporal workflow per chunk; use bounded activities/batches inside the resource indexing workflow.

## 10. Versioning and reprocessing policy

Keep pipeline stage versions separate from application deployment versions.

| Change | Orchestration action |
|---|---|
| Worker code deployment with no output change | No automatic reprocessing. |
| MIME parser/body selection/normalisation change | Explicit content reprocessing, followed by indexing. |
| Attachment extractor change | Re-extract eligible attachments, then index affected content. |
| Chunking profile change | Re-index from persisted extracted content. |
| Embedding profile/model/dimension change | Generate new embeddings/index profile from existing chunks or re-chunk if the profile requires it. |
| Lexical index configuration change | Rebuild the relevant lexical index. |
| Reranker or answer-prompt change | No offline pipeline reprocessing. |

For index migrations, build the new profile alongside the active one, validate completion and quality, then switch the active profile in a separate activation step. Preserve the previous profile during the rollback window.

The reprocessing workflow must use the earliest affected stage; do not re-download raw email from Stalwart when the persisted raw snapshot is sufficient.

## 11. Observability and operations

### 11.1 Metrics

Expose metrics without personal content:

- Workflows started, completed, failed, cancelled, and timed out by workflow type.
- Activity attempts, retry counts, and duration by activity/task queue.
- Outbox backlog size, oldest pending event age, dispatch latency, and duplicate dispatch count.
- Per-stage throughput and processing latency.
- Processing outcomes: succeeded, skipped, stale, unsupported, terminal failure.
- Reprocessing progress and estimated remaining resource count.
- Per-account concurrency throttling counts.
- Database connection failures, pool saturation, and transaction latency.
- Object-storage and JMAP error categories.

Use account/environment identifiers only where operationally required, with access-controlled logs and bounded-cardinality metrics. Do not use email addresses, subjects, sender names, message IDs, or resource IDs as metric labels.

### 11.2 Logs and traces

Allowed diagnostic fields include:

- workflow ID and run ID;
- activity type and attempt number;
- opaque account/environment/resource identifiers where required;
- event ID and schema version;
- profile IDs;
- generation and content hash;
- error category and timing.

Never log email bodies, extracted text, attachment names when sensitive, credentials, tokens, database connection strings, or raw provider responses that may contain content.

### 11.3 Alerts

Alert on:

- An outbox backlog older than the agreed SLO.
- Repeated workflow/activity failures for an account or task queue.
- Invalid credentials or secret resolution failures.
- Environment-resolution failures or registry inconsistency.
- Sustained worker queue backlog or saturation.
- Reprocessing stuck beyond its expected operational window.
- Any cross-environment authorization/ownership check failure.

## 12. Implementation phases

### Phase 0 — Repository and contract audit

**Tasks**

- Map existing workflow/activity stubs and worker bootstrap code.
- Confirm which pipeline use cases are already callable from application code.
- Confirm outbox schemas, event contracts, and dispatch ownership for all three stages.
- Confirm current control-registry and secret-provider interfaces.
- Identify any static global database session/engine assumptions that prevent per-environment resolution.
- Record gaps; do not rewrite working pipeline stages.

**Deliverable:** short implementation gap list and confirmed workflow/event contract map.

### Phase 1 — Shared identity and environment resolution for workers

**Tasks**

- Reuse the shared `rosalind_identity` token/account semantics.
- Implement or complete the worker workload identity adapter.
- Implement `UserEnvironmentResolver` and `SecretProvider` ports/adapters.
- Resolve environment by server-derived `account_id`; verify account and environment status/ownership.
- Implement service-specific database credential lookup and database session factory integration.
- Implement scoped object-storage access and source JMAP secret resolution.
- Ensure secrets are not cached beyond their validity/rotation version and never enter workflow state.

**Acceptance criteria**

- A worker can resolve an active user's environment without receiving a user JWT.
- Suspended, missing, ambiguous, or non-ready environments fail closed.
- A source worker can retrieve only the relevant source-account JMAP credential.
- Each service connects with its own least-privilege database role.
- Tests prove a role/credential for User A cannot connect to User B's database.

### Phase 2 — User-facing API authorization and workflow starters

**Tasks**

- Add or complete authenticated endpoints/use cases for starting, pausing, resuming, stopping, and inspecting source-account sync.
- Add an explicit authorized operation for requesting reprocessing.
- Validate Keycloak JWT and resolve `(issuer, subject)` to account on every user-facing request.
- Resolve source-account/environment ownership server-side.
- Start/signal Temporal workflows using deterministic IDs and documented conflict/reuse policies.
- Ensure API responses expose lifecycle/status metadata only.
- Ensure user JWTs and credentials are not forwarded to Temporal.

**Acceptance criteria**

- A user cannot start, inspect, pause, or reprocess another user's source account.
- A client-supplied environment ID cannot redirect an operation.
- Duplicate start requests return a stable existing workflow/status rather than creating duplicate sync loops.
- Suspended/deleted accounts cannot start new work.

### Phase 3 — Source workflow and outbox orchestration

**Tasks**

- Implement or complete `SourceAccountWorkflow` on `source-jmap-io`.
- Add deterministic workflow identity and one-active-workflow semantics.
- Integrate the existing JMAP sync/capture use cases as activities.
- Drain source outbox rows in bounded batches.
- Start `ProcessEmailWorkflow` for `source.email.raw_captured` using deterministic IDs.
- Handle duplicate starts and dispatch retries safely.
- Implement pause/resume/stop signals and Continue-As-New.

**Acceptance criteria**

- A newly captured email creates a durable source outbox event.
- The event starts one logical processing workflow even under duplicate dispatch.
- A failed Temporal start leaves the outbox event eligible for retry.
- The source workflow never holds a long-lived database session or secret.

### Phase 4 — Content and indexing workflow chaining

**Tasks**

- Implement or complete `ProcessEmailWorkflow` on `content-processing`.
- Invoke the existing extraction use case; do not reimplement extraction.
- Ensure content persistence and `content.ready` outbox write share one transaction.
- Dispatch `content.ready` to `IndexContentWorkflow` using deterministic workflow identity.
- Implement or complete `IndexContentWorkflow` on `indexing`.
- Invoke the existing chunking/embedding/index persistence use case.
- Apply generation, content-hash, lifecycle, and profile checks immediately before writes.
- Ensure workflow/activity outputs are content-free.

**Acceptance criteria**

- A captured email reaches content processing and indexing without synchronous API coupling.
- Duplicate events and activity retries do not duplicate logical extraction/index results.
- A stale generation cannot commit content or index rows.
- An indexing failure can be retried without repeating successful upstream extraction unnecessarily.

### Phase 5 — Reprocessing and profile migration orchestration

**Tasks**

- Implement `ReprocessEnvironmentWorkflow` on `maintenance`.
- Support bounded resource enumeration and per-resource child/workflow starts.
- Determine the earliest affected stage from requested target profiles.
- Add per-account and global concurrency/rate limits.
- Track migration progress and terminal failures.
- Integrate with existing blue-green profile activation and rollback controls.
- Require an explicit authorized operation; never trigger a fleet reprocess just because a worker image was deployed.

**Acceptance criteria**

- Existing raw snapshots and extracted content are reused whenever valid.
- New profile output can be built without replacing the active profile prematurely.
- New profile activation occurs only after successful completion and validation.
- Backfill load cannot starve normal incoming-email processing.

### Phase 6 — Reliability, observability, and production hardening

**Tasks**

- Define activity retry policies and non-retryable error categories.
- Add heartbeat/cancellation handling for long activities.
- Add outbox backlog, workflow, activity, and worker saturation metrics.
- Add redacted structured logs and tracing correlation.
- Add alerts and operator runbooks for stuck outbox rows, invalid credentials, failed environments, and stuck migrations.
- Verify Temporal namespace/task queue access controls and network isolation.
- Load test concurrent users, database connection limits, and backfill behaviour.

**Acceptance criteria**

- Transient failures recover automatically without data loss.
- Permanent failures become visible and do not retry indefinitely.
- Operators can identify a failed stage using metadata only.
- No personal content or secrets appear in Temporal history, logs, metrics, or traces.

## 13. Testing strategy

Tests should cover identity, tenant isolation, workflow semantics, and failure recovery. Use real PostgreSQL integration tests (with the same required extensions as production) for database/outbox/transaction behaviour; do not substitute SQLite for these tests.

### 13.1 Authentication and isolation

- Invalid, expired, wrong-issuer, and wrong-audience JWTs are rejected at API boundaries.
- `(issuer, subject)` resolves to the correct account; email/profile claims do not identify accounts.
- User A cannot start or inspect User B's workflow.
- A forged `account_id`, `environment_id`, `source_account_id`, or resource ID is rejected unless it is verified as belonging to the authenticated account.
- Worker identity cannot access control-plane operations outside its role.
- User A's service credential cannot connect to User B's database or access User B's bucket.
- Suspended, deleting, deleted, and unavailable environments fail closed.
- Secret rotation invalidates stale client/connection caches.

### 13.2 Outbox and workflow reliability

- Data commit and outbox insertion are atomic.
- Crash after commit but before dispatch leaves an event that can be dispatched later.
- Crash after Temporal accepts a start but before the outbox row is marked dispatched is safe under duplicate dispatch.
- Duplicate outbox delivery starts one logical workflow.
- Outbox dispatch uses bounded batches and safe claiming/lease semantics.
- Malformed or unknown-version events are quarantined/marked terminal without exposing content.

### 13.3 Pipeline orchestration

- `raw_captured` starts content processing.
- `content.ready` starts indexing.
- A successful content workflow does not require the API to remain online.
- An indexing retry does not repeat completed content extraction.
- Long-running source workflows continue safely through Continue-As-New.
- Pause/resume/stop signals behave correctly.

### 13.4 Idempotency and stale work

- Same event and same generation/profile produce no duplicate logical output.
- A late generation-N activity cannot overwrite generation N+1.
- A deletion tombstone fences outstanding content/indexing activities.
- A stale profile cannot become active after a newer migration is selected.
- Concurrent events for one resource are serialised or safely resolved through generation/version checks.

### 13.5 Reprocessing

- Parser changes begin at content processing.
- Chunking changes begin at indexing.
- Embedding changes reuse chunks where the new profile permits it.
- Deployment without profile change does not schedule backfill.
- New profile activation is atomic from the retrieval perspective.
- Backfills obey account/global concurrency limits.

## 14. Definition of done

The orchestration and authentication work is complete when:

- User-initiated operations are authenticated through Keycloak and authorized against the control registry.
- Workers authenticate as services and resolve the user's environment at activity execution time.
- No user JWT, database credential, JMAP token, or personal content is stored in Temporal workflow state.
- A newly captured email is processed asynchronously through the existing content and indexing stages.
- All durable state and outputs remain in the correct user's database and object-storage bucket.
- Outbox dispatch is retryable and duplicate-safe.
- Activities are idempotent and generation-fenced.
- Reprocessing is explicit, profile-aware, rate-limited, and supports blue-green activation.
- Cross-user isolation and failure-recovery tests pass.
- Operational metrics, logs, alerts, and runbooks are in place.

## 15. Decisions to record in ADRs

Record the following decisions before or during implementation:

1. **Shared compute, per-user data:** one shared worker fleet processes all users; no per-user pipeline deployment.
2. **Temporal orchestration:** Temporal task queues coordinate source, content, indexing, and maintenance work; no additional message broker.
3. **User authentication boundary:** Keycloak JWTs are validated at API boundaries only; user tokens are not propagated into workflows.
4. **Worker authentication:** workers use workload identity and least-privilege service roles.
5. **Environment resolution:** every activity resolves the account's current personal environment server-side and fails closed.
6. **Outbox delivery:** at-least-once dispatch, deterministic workflow IDs, and idempotent activities.
7. **Reprocessing:** profile-versioned and explicitly requested; code deployment alone does not trigger reprocessing.
8. **Fair scheduling:** normal new-email work has priority over historical backfills, with per-account and global concurrency limits.

## 16. Repository references

Use the following existing documents and contracts as the implementation source of truth:

- `DESIGN.md` — overall architecture, identity model, environment registry, data-plane boundaries, outbox rules, and security invariants.
- `docs/features/source_ingestion/rosalind-source-integration-service.md` — source integration and JMAP sync behaviour.
- `docs/features/source_ingestion/rosalind-content-processing-service.md` — extraction behaviour and content persistence.
- `docs/features/source_ingestion/rosalind-indexing-service.md` — chunking, embeddings, indexing profiles, and activation.
- `docs/features/rag/rosalind-rag-implementation-plan.md` — existing RAG service plan.
- `docs/adrs/ADR-001-per-user-mail-environment.md` — per-user environment isolation.
- The shared `rosalind_contracts` and `rosalind_identity` packages — authoritative event and identity contracts.

If an implementation detail in this plan conflicts with an existing, newer contract or ADR, update the plan/ADR deliberately rather than silently creating a second contract.
