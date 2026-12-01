# Rosalind — Database Migration Management Implementation Plan

**Status:** Proposed implementation plan  
**Scope:** Coordinated schema migrations across Rosalind's per-user PostgreSQL databases  
**Selected approach:** Alembic + Temporal + PostgreSQL advisory locks + a thin Rosalind migration-management module

---

## 1. Objective

Rosalind provisions an independent PostgreSQL database for each user's personal data environment. Multiple application services own separate parts of that database, including Source Integration, Content Processing and Indexing.

The migration system must safely manage schema changes across this database fleet as users and PostgreSQL clusters are added. It must support:

- Independent schema ownership and migration histories for each service.
- Explicit ordering where one service's schema depends on another service's schema being present.
- Coordinated upgrades across many user databases.
- Bounded rollout concurrency, including limits per PostgreSQL cluster.
- New-user database provisioning using the same migration definitions as existing users.
- Resumable execution, failure isolation, observability and operational repair.
- Local, user-controlled and Rosalind-managed environments without requiring the control plane to have unrestricted access to every database.

The system should reuse established migration and workflow engines. Rosalind should implement only the fleet-specific coordination and environment integration.

## 2. Architectural decisions

| Concern | Decision |
|---|---|
| Schema migration engine | Alembic |
| Migration orchestration | Temporal |
| Migration locking | PostgreSQL session-level advisory lock, one lock per database |
| Migration ownership | Each application service owns its own migration history and schema |
| Alembic version tracking | One version table per service, in that service's PostgreSQL schema |
| Migration dependency ordering | Immutable release manifest with explicit service dependencies |
| Fleet/environment discovery | Rosalind control-plane environment registry |
| Fleet rollout status | Control-plane migration release and run records |
| Actual schema state | Alembic version tables in each target database |
| Migration artifact | Immutable `rosalind-migrator` image, identified by image digest |
| Data backfills | Separate resumable Temporal workflows or application jobs, not large Alembic migrations by default |
| Schema compatibility | Expand-and-contract; applications must tolerate rollout skew |

### 2.1 Reuse versus build

**Reuse:**

- Alembic for migration definitions, revision graphs and execution.
- SQLAlchemy for database connectivity and connection management.
- Temporal for durable fleet-wide and per-database workflow execution.
- PostgreSQL advisory locks for mutual exclusion on a target database.
- Existing secrets management for database credentials.

**Build in Rosalind:**

- Migration release manifest and validation.
- Environment-to-database resolution.
- Migration planning across service dependencies.
- Temporal workflows for release and per-environment migration.
- Bounded rollout and cluster-level concurrency controls.
- Central migration status, diagnostics and operational reporting.
- Provisioning integration for new user environments.

Do not build a new schema migration language, migration diff engine or general-purpose database deployment platform.

## 3. High-level architecture

```text
                    Application release
                            |
                            v
                 Immutable migration manifest
                            |
                            v
                   Rosalind control plane
                   +--------------------+
                   | Environment registry|
                   | Release registry    |
                   | Migration run state |
                   +--------------------+
                            |
                            v
                  Temporal migration workflow
                            |
                 bounded migration worker pool
                            |
             +--------------+--------------+
             |              |              |
             v              v              v
          User DB A      User DB B      User DB C
          PostgreSQL    PostgreSQL     PostgreSQL
             |              |              |
        advisory lock  advisory lock  advisory lock
             |              |              |
        +----+----+    +----+----+    +----+----+
        | Alembic |    | Alembic |    | Alembic |
        | source  |    | source  |    | source  |
        | content |    | content |    | content |
        | indexing|    | indexing|    | indexing|
        +---------+    +---------+    +---------+
```

The control plane coordinates migrations. Migration workers execute the immutable migration artifact against resolved target environments. Each target database remains authoritative for its actual Alembic revisions.

### 3.1 Control-plane database versus user databases

Keep these distinct:

- **Control-plane database:** environment registry, release manifests, rollout status, migration run records and operational metadata. It is not the store for users' canonical emails, content or embeddings.
- **User database:** that user's application schemas and their Alembic version tables.

The control-plane database has its own ordinary deployment/migration lifecycle. It is not one of the per-user service migration histories.

### 3.2 Local and user-controlled deployments

For Rosalind-managed environments, migration workers can connect to target PostgreSQL clusters through controlled network paths and credentials.

For local or user-controlled environments, the migration executor should run inside or near the user's environment. The control plane may coordinate a release through an authenticated deployment agent or local management process, but should not require permanent, unrestricted inbound database access.

A target environment must not be marked ready for a release until its required migrations have completed and validation has passed.

## 4. Database and schema organisation

Use one PostgreSQL database per user, with service-owned PostgreSQL schemas inside each database.

Example:

```text
user_<environment>
|
+-- source
|   +-- alembic_version
|   +-- emails
|   +-- email_threads
|   +-- mailboxes
|   +-- participants
|   +-- email_mailboxes
|   +-- sync_states
|
+-- content
|   +-- alembic_version
|   +-- extracted_contents
|   +-- extraction_runs
|   +-- attachments
|   +-- document_artifacts
|
+-- indexing
|   +-- alembic_version
|   +-- chunks
|   +-- embeddings
|   +-- embedding_profiles
|
+-- user_platform  (only if user-environment metadata is needed here)
    +-- ...
```

The exact table names are owned by the respective service specifications. This plan defines the migration ownership convention, not the complete application schema.

### 4.1 Service ownership

- Source Integration owns `source.*`.
- Content Processing owns `content.*`.
- Indexing owns `indexing.*`.
- A user-environment platform schema, if required, must have an explicitly named owner.
- Control-plane tables live in the control-plane database, not in every user database.

A service migration must not create, alter or drop tables in another service's schema.

### 4.2 Alembic version tables

Each service has a separate migration environment and version table:

- `source.alembic_version`
- `content.alembic_version`
- `indexing.alembic_version`

Configure Alembic with a service-specific `version_table` and `version_table_schema`. Ensure the service schema exists before Alembic tries to create its version table; schema bootstrap is part of environment provisioning or migration preflight.

Each service has its own migration directory and revision graph. A service's revision IDs are opaque identifiers, not ordered version numbers. Compare actual revision graph state using Alembic, not string or lexical ordering.

### 4.3 Cross-service references

Do not create cross-service PostgreSQL foreign keys.

For example, `content.extracted_contents.source_email_id` may refer to a canonical email in `source.emails`, but Content Processing must validate the reference through an application-level repository/interface.

Use:

- Stable Rosalind UUIDs for resource identity.
- Application-level existence and lifecycle checks.
- Idempotent event processing.
- Periodic reconciliation for dangling or stale references.

Keep ordinary foreign keys and constraints within a service-owned schema where they are useful and do not violate the ownership boundary.

## 5. Migration repository and artifact organisation

A suggested repository layout:

```text
rosalind/
|
+-- apps/
|   +-- api/
|   +-- migration_worker/
|   +-- local_environment_agent/       # when local execution is supported
|
+-- modules/
|   +-- environments/
|   |   +-- domain/
|   |   +-- application/
|   |   +-- infrastructure/
|   |
|   +-- migration_management/
|       +-- domain/
|       +-- application/
|       |   +-- validate_manifest.py
|       |   +-- build_migration_plan.py
|       |   +-- discover_environments.py
|       |   +-- record_migration_run.py
|       |   +-- validate_result.py
|       +-- orchestration/
|       |   +-- release_workflow.py
|       |   +-- database_workflow.py
|       +-- infrastructure/
|           +-- alembic_runner.py
|           +-- connection_resolver.py
|           +-- advisory_lock.py
|           +-- cluster_capacity.py
|
+-- services/
|   +-- source_integration/
|   |   +-- migrations/
|   |       +-- env.py
|   |       +-- versions/
|   +-- content_processing/
|   |   +-- migrations/
|   |       +-- env.py
|   |       +-- versions/
|   +-- indexing/
|       +-- migrations/
|           +-- env.py
|           +-- versions/
|
+-- releases/
|   +-- 1.0.0.yaml
|   +-- 1.1.0.yaml
|
+-- images/
    +-- migrator/
```

A monorepo is appropriate initially. Migration ownership remains service-specific even when migration code is in one repository.

### 5.1 Immutable migrator image

Build a dedicated `rosalind-migrator` image containing:

- The migration-management runner.
- Alembic and SQLAlchemy dependencies.
- All service migration scripts included in that release.
- The immutable release manifest.
- The code required to validate the target schema after migration.

Record and deploy the image by immutable digest, not by a mutable tag such as `latest`.

The same artifact must be used for canary and subsequent rollout batches. This ensures that every target receives exactly the migration definitions that were tested.

## 6. Release manifest and dependency model

Each application release must include an immutable manifest that declares the target Alembic revision for every service schema that participates in the release.

Example:

```yaml
manifest_version: 1
release_id: "1.2.0"
artifact: "registry.example/rosalind-migrator@sha256:<immutable-digest>"

components:
  source:
    migration_environment: "services.source_integration.migrations"
    target_revision: "<source-alembic-revision>"
    depends_on: []

  content:
    migration_environment: "services.content_processing.migrations"
    target_revision: "<content-alembic-revision>"
    depends_on:
      - source

  indexing:
    migration_environment: "services.indexing.migrations"
    target_revision: "<indexing-alembic-revision>"
    depends_on:
      - content
```

The values above are placeholders. Real releases must contain exact Alembic revision identifiers and an immutable artifact digest.

### 6.1 Manifest validation

Before starting a rollout, validate that:

- Every referenced migration environment exists in the artifact.
- Every target revision exists in its service's Alembic revision graph.
- No dependency refers to an unknown component.
- The dependency graph is acyclic.
- Every required component has a target revision or an explicit policy for remaining unchanged.
- The manifest and migrator artifact are immutable and have matching release identifiers.
- The migration plan is compatible with the supported source schema and application release policy.

The orchestrator computes a topological order from `depends_on`. Never infer ordering from YAML order, service names or Alembic revision strings.

### 6.2 Migration order

The initial dependency order is:

```text
source
  |
  v
content
  |
  v
indexing
```

Run components sequentially within one user database by default. Independent components may be parallelised later only when their ownership and database-locking implications have been explicitly evaluated.

## 7. Control-plane data model

The control plane needs an environment registry and migration rollout records.

### 7.1 Environment registry

Reuse or extend the existing environment registry. At minimum, it must resolve:

| Field | Purpose |
|---|---|
| `environment_id` | Stable identifier for the user's personal data environment |
| `user_id` | Environment owner/reference |
| `deployment_type` | Rosalind-managed, user-controlled or local |
| `postgres_cluster_id` | Physical PostgreSQL cluster or connection target |
| `database_name` | Database within that cluster |
| `region` | Deployment region |
| `credentials_secret_ref` | Reference to database credentials, never the password itself |
| `status` | Provisioning, active, suspended, migrating, unavailable, etc. |

One PostgreSQL cluster may host many independent user databases. Do not assume one cluster per user.

For local or user-controlled deployments, the registry may store a deployment-agent reference rather than a centrally reachable database endpoint.

### 7.2 Migration releases

Suggested `migration_releases` fields:

- `id`
- `release_id`
- `manifest_digest`
- `migrator_image_digest`
- `status`
- `created_at`
- `started_at`
- `completed_at`

A release record identifies the immutable migration plan used for a rollout.

### 7.3 Migration runs

Suggested `database_migration_runs` fields:

- `id`
- `release_id`
- `environment_id`
- `service_name`
- `previous_revision`
- `target_revision`
- `status`
- `attempt_count`
- `temporal_workflow_id`
- `started_at`
- `completed_at`
- `error_code`
- `sanitised_error_message`

Recommended statuses:

- `PENDING`
- `RUNNING`
- `SUCCEEDED`
- `FAILED`
- `BLOCKED`
- `SKIPPED`

The central records are operational reporting and orchestration state. **The Alembic version table inside the target database remains authoritative for its actual schema revision.** If central status disagrees with the target database, inspect the target database before deciding what to do next.

Do not place user content, email data or secrets in migration run records, workflow arguments or logs.

## 8. Migration execution and locking

### 8.1 One database workflow per environment

Use Temporal to coordinate the rollout:

```text
MigrationReleaseWorkflow
|
+-- canary DatabaseMigrationWorkflow(environment A)
+-- canary DatabaseMigrationWorkflow(environment B)
|
+-- batch DatabaseMigrationWorkflow(environment C)
+-- batch DatabaseMigrationWorkflow(environment D)
+-- ...
```

`MigrationReleaseWorkflow` is one workflow per application release. It selects eligible environments, runs a canary cohort, evaluates results and then proceeds in bounded batches.

`DatabaseMigrationWorkflow` is one child workflow per target environment. It applies the service migrations to that environment in dependency order.

### 8.2 Database workflow steps

For each environment:

1. Resolve the environment and its deployment route.
2. Check that the environment is eligible and reachable.
3. Acquire a cluster-level migration capacity slot.
4. Connect to the target database.
5. Acquire the database-level advisory lock.
6. Ensure required service schemas and extensions exist.
7. Inspect actual Alembic revisions for all participating services.
8. Calculate the migration plan from actual state to manifest target revisions.
9. Execute migrations in topological dependency order.
10. Validate that actual revisions match the manifest targets.
11. Run service-specific schema smoke checks.
12. Record results in the control plane.
13. Release the database lock and cluster capacity slot.

Use a `finally`-style cleanup path for connection, lock and capacity-slot handling. PostgreSQL releases session-level advisory locks when their database session terminates, but the runner should still explicitly unlock on successful completion.

### 8.3 Advisory lock implementation

Use a stable, namespaced advisory lock key for Rosalind migrations. The lock should be shared by all services and all migration runners targeting the same user database.

A session-level lock is appropriate because the migration may span multiple transactions. The lock must remain held on the same PostgreSQL session for the entire migration plan.

Important implementation requirement:

- Acquire the lock using a SQLAlchemy connection.
- Pass that same live connection into Alembic's programmatic migration environment.
- Do not acquire the lock in one connection and execute Alembic through another.
- Avoid connection-pool modes that do not preserve session affinity for the lock session.
- If the connection drops, the lock is released by PostgreSQL; a retry must reconnect, reacquire the lock and inspect actual schema state before proceeding.

Use a non-blocking acquisition with bounded retry/backoff or a bounded wait, so one stuck migration does not create an invisible queue of indefinitely blocked sessions.

### 8.4 Cluster-level concurrency

A database advisory lock protects one database. It does not protect a shared PostgreSQL cluster from too many simultaneous migrations against different databases.

Implement bounded concurrency at two levels:

- Global migration worker concurrency.
- Per-cluster migration concurrency.

The per-cluster limit must work across multiple orchestrator/worker replicas. Do not rely solely on an in-memory semaphore. A first implementation can use durable capacity leases in the control-plane database or cluster-specific worker/task-queue capacity with centrally enforced limits.

Start conservatively and tune using migration duration, connection pressure, CPU, I/O and lock contention.

## 9. Temporal workflow design

### 9.1 `MigrationReleaseWorkflow`

Responsibilities:

- Load and validate an immutable release manifest.
- Determine eligible environments.
- Divide the rollout into canary and subsequent cohorts.
- Start per-environment child workflows with bounded concurrency.
- Collect success/failure outcomes.
- Pause or stop rollout when configured failure thresholds are exceeded.
- Support operator cancellation and controlled resumption.
- Record release completion or partial failure.

Possible rollout controls:

- Canary cohort size.
- Batch size.
- Maximum global concurrent migrations.
- Maximum concurrent migrations per PostgreSQL cluster.
- Failure threshold and pause policy.
- Optional manual approval between canary and broad rollout.

### 9.2 `DatabaseMigrationWorkflow`

Responsibilities:

- Resolve the target environment.
- Acquire capacity and database locks through activities.
- Inspect target schema revisions.
- Execute the migration plan sequentially.
- Validate results.
- Report a durable outcome.

All database operations and migration execution belong in Temporal Activities, not in Workflow code. Workflow code must remain deterministic.

Pass only environment IDs, release IDs, service names, target revisions and other non-sensitive identifiers to workflows. Do not put database credentials, connection strings, email content or other personal data in Temporal workflow arguments or history.

### 9.3 Activity reliability

Activities must be safe to retry, but migration retry policy must account for partially applied migrations.

On every retry:

1. Re-resolve the environment and credentials.
2. Reacquire the cluster capacity slot and database lock.
3. Read the actual Alembic revision from the target database.
4. Recalculate the remaining work.
5. Retry only when the failure is classified as recoverable and the migration's partial-execution behaviour is understood.

A lost connection after a successful migration commit must not cause the system to blindly rerun the migration. The next attempt should inspect the actual Alembic revision first.

Do not automatically retry unknown migration-script failures or automatically downgrade production databases. Mark them failed or blocked for diagnosis and repair.

For long-running activities, configure appropriate activity timeouts and heartbeats. Workflow history must contain operational metadata only, not database contents.

## 10. Alembic implementation conventions

### 10.1 Independent environments

Each service has:

- Its own migration directory.
- Its own `env.py` and migration metadata.
- Its own Alembic revision graph.
- Its own `alembic_version` table in its schema.
- Its own migration tests and ownership rules.

Example configuration:

```python
context.configure(
    connection=connection,
    target_metadata=target_metadata,
    version_table="alembic_version",
    version_table_schema="content",
    include_schemas=True,
)
```

The actual `env.py` must accept an externally supplied SQLAlchemy connection so the migration runner can hold the advisory lock on that same session.

### 10.2 Schema bootstrap

Ensure the service schema exists before Alembic is configured to store its version table there. This can be handled by the environment provisioning bootstrap or by a narrowly scoped migration preflight executed under the database lock.

### 10.3 Migration authoring rules

Every migration must:

- Modify only its owning service schema.
- Be reviewed and tested against a representative previous schema.
- Have a clear upgrade path.
- Provide a downgrade only where downgrade is safe and meaningful; do not assume all production data changes are reversible.
- Avoid long-running data transformations in schema migration scripts.
- Use explicit, reviewed SQL for operations that autogeneration cannot safely infer.
- Account for PostgreSQL transactional and non-transactional DDL behaviour.
- Be compatible with the expand-and-contract policy.

Autogenerated Alembic migrations must always be reviewed. Autogeneration is a convenience, not proof that a migration is correct.

### 10.4 Extensions

If Indexing uses pgvector, extension installation must be part of environment provisioning or an explicitly owned database migration step. PostgreSQL extensions are installed per database. The deployment role must have the required privileges, and the extension version should be checked during preflight.

## 11. New-user provisioning

New database provisioning must use the same release manifest and migration artifact as upgrades to existing databases.

Provisioning flow:

```text
User/environment registration
          |
          v
Allocate PostgreSQL cluster and database
          |
          v
Create database and required extensions
          |
          v
Register environment
          |
          v
Run migration release workflow
          |
          v
Validate all required service schemas
          |
          v
Seed minimal environment configuration
          |
          v
Mark environment ACTIVE
```

Do not expose the environment to application workers until required migrations and validation have succeeded.

Do not maintain a separate hand-built schema creation path for new users.

A prebuilt baseline schema may be considered later if replaying the complete migration history becomes a provisioning bottleneck. If introduced, it must be versioned, reproducible and validated against the exact Alembic revision it represents. Do not use Alembic stamping to claim a revision unless the database schema actually matches that revision.

## 12. Application/schema compatibility

User databases will not all migrate at the same instant. Application code must tolerate supported schema-version skew during rolling deployment.

Use the expand-and-contract pattern for breaking schema changes.

Example: renaming `subject` to `display_subject`:

1. **Expand:** add `display_subject`; application writes both fields.
2. **Backfill:** populate the new field through a resumable data workflow.
3. **Transition:** application reads the new field, with a controlled fallback if required.
4. **Observe:** confirm all supported application versions and databases use the new field.
5. **Contract:** remove the old field only in a later release, after old application versions can no longer require it.

The release process must define a supported compatibility window between application code and schema revisions. A database that has not reached the minimum supported schema must not be served by application code that requires a newer schema.

## 13. Schema migrations versus data migrations

Use Alembic for schema operations:

- Create or alter tables and columns.
- Add indexes and constraints.
- Create service schemas and required database objects.
- Manage extension requirements where appropriate.

Use separate Temporal workflows or application jobs for large data transformations:

- Large backfills.
- Content representation changes.
- Embedding regeneration.
- Resource reclassification.
- Bulk reprocessing.

Data backfills should be resumable, batched, observable and idempotent. They should not hold long schema migration locks or make a normal schema deployment wait for hours unless the application explicitly requires that sequencing.

## 14. Rollout, failure handling and recovery

### 14.1 Rollout strategy

1. Build and test the immutable migrator artifact.
2. Validate the release manifest and dependency graph.
3. Run migrations on disposable test databases representing supported previous revisions.
4. Migrate a canary cohort.
5. Validate application health and migration metrics.
6. Continue in bounded batches.
7. Pause when configured failure thresholds are exceeded.
8. Resume after diagnosis or corrective release.

Canary environments should represent relevant deployment types and PostgreSQL cluster configurations, not simply the first few records in the registry.

### 14.2 Failure isolation

A failure on one user's database should not automatically block unrelated databases. The release workflow should continue where policy allows, while reporting the failed environment.

Pause the broader rollout when failures indicate a systemic problem, such as:

- A migration fails on multiple independent databases.
- A canary fails a schema validation check.
- Connection or lock contention exceeds configured limits.
- The migration artifact or manifest is invalid.

### 14.3 Recovery rules

- Never infer the actual database revision from central workflow status alone.
- Inspect Alembic version tables before retrying.
- Preserve failed-run diagnostics without logging credentials or personal content.
- Distinguish transient connectivity failures from migration-script failures.
- Do not blindly rerun a partially applied non-transactional migration.
- Prefer corrective forward migrations over automatic production downgrades.
- Provide an operator procedure for marking a run blocked, repairing a database and resuming from its actual revision.

## 15. Security and operational requirements

### Security

- Store database credentials in a secrets manager; store only secret references in the environment registry.
- Use a dedicated migration identity with only required privileges.
- Restrict network connectivity between migration workers and PostgreSQL clusters.
- Do not put connection strings or secrets in Temporal workflow arguments, logs or central run records.
- Redact SQL parameters and database error details where they could contain personal data.
- Audit privileged migration actions and manual interventions.
- For user-controlled deployments, execute through a trusted local deployment agent or equivalent user-authorised mechanism.

### Observability

Track at least:

- Environments eligible, pending, running, succeeded, failed and blocked per release.
- Migration duration by service, revision and PostgreSQL cluster.
- Number of retries and retry reasons.
- Lock wait duration and lock acquisition failures.
- Connection failures and cluster capacity saturation.
- Current known schema revision by environment and service.
- Environments below the minimum supported schema.
- Canary and batch rollout outcomes.

Provide structured logs keyed by release ID, environment ID, workflow ID, service name and target revision. Avoid logging personal data.

### Operations

Provide commands or administrative actions equivalent to:

```text
rosalind-migrate validate-manifest <release>
rosalind-migrate plan <environment> <release>
rosalind-migrate status <environment>
rosalind-migrate status --release <release>
rosalind-migrate apply <environment> <release>
rosalind-migrate resume <environment> <release>
```

These are proposed CLI operations, not existing commands. The CLI should call the same application services and workflows as the control plane, rather than implementing a second migration path.

## 16. Testing strategy

### Unit tests

- Manifest parsing and validation.
- Dependency graph construction and cycle detection.
- Migration plan calculation.
- Environment eligibility rules.
- Retry classification.
- Release and per-database workflow logic.

### Integration tests

Use disposable PostgreSQL databases to test:

- Independent Alembic version tables for all services.
- Service schema bootstrap.
- Migration order: source, content, indexing.
- Re-running an already completed release.
- Upgrading from every supported previous revision.
- Advisory lock exclusion between concurrent migration runners.
- Lock release after connection termination.
- Migration runner passing the locked connection into Alembic.
- Extension and permission checks for pgvector where applicable.
- Recovery after a connection drops during or immediately after migration.
- Central run status versus actual Alembic version state.

### Fleet and workflow tests

- Multiple environments across multiple PostgreSQL clusters.
- Global and per-cluster concurrency limits.
- Canary failure and rollout pause.
- One environment failing while others succeed.
- Environment unavailable during rollout and later resuming.
- Local/user-controlled environment execution through its deployment agent.
- New-user provisioning from an empty database.

### Migration compatibility tests

- Old application code against the expanded schema.
- New application code against the supported older schema where promised.
- Expand/backfill/contract sequence.
- Large backfill interruption and resumption.

## 17. Implementation milestones

### Milestone 1 — Migration ownership and Alembic conventions

- Establish the service-owned PostgreSQL schema naming convention.
- Create independent Alembic environments for Source Integration, Content Processing and Indexing.
- Configure distinct Alembic version tables in each service schema.
- Ensure schemas exist before version-table creation.
- Add migration authoring rules and ownership checks.
- Add tests proving that each service migration only modifies its own schema.

**Exit criteria:** a disposable user database can be migrated independently by each service, with separate version histories and no cross-service migration ownership.

### Milestone 2 — Release manifests and migrator artifact

- Define and validate the release manifest format.
- Store exact target revision IDs and dependency edges.
- Build the immutable `rosalind-migrator` image.
- Implement a programmatic Alembic runner that accepts a supplied SQLAlchemy connection.
- Add commands to validate a manifest, inspect a migration plan and inspect target revisions.

**Exit criteria:** the same immutable artifact can calculate and apply a deterministic migration plan against a disposable database.

### Milestone 3 — Environment resolution and safe locking

- Integrate with the environment registry.
- Resolve cluster/database location and secret references.
- Implement database-level session advisory locking.
- Ensure the lock and Alembic execution use the same PostgreSQL session.
- Implement schema preflight and post-migration revision validation.

**Exit criteria:** concurrent migration attempts against the same database cannot execute simultaneously; separate databases can be migrated independently.

### Milestone 4 — Temporal orchestration

- Implement `MigrationReleaseWorkflow`.
- Implement `DatabaseMigrationWorkflow`.
- Put database calls and Alembic execution in Activities.
- Add activity timeouts, heartbeats and retry classification.
- Ensure retries inspect actual Alembic state before doing work.
- Keep workflow arguments free of credentials and user content.

**Exit criteria:** a release can upgrade several disposable databases, survive worker restarts and report per-database outcomes.

### Milestone 5 — Fleet rollout controls and reporting

- Add canary cohorts and bounded batches.
- Add global migration concurrency limits.
- Add per-PostgreSQL-cluster capacity limits using a distributed/durable mechanism.
- Add configurable failure thresholds and rollout pause/resume.
- Persist central migration release and run records.
- Expose fleet status and actionable diagnostics.

**Exit criteria:** a multi-cluster test fleet can be upgraded without unbounded connection or migration pressure, and failures are isolated and observable.

### Milestone 6 — New-user provisioning and environment agents

- Invoke the same migration release process during user database provisioning.
- Prevent environment activation until required migrations pass.
- Define the local/user-controlled migration-agent contract.
- Support offline environments and retry on reconnection.
- Validate supported schema versions before application services use an environment.

**Exit criteria:** new and existing environments use the same migration artifact and release definitions, regardless of deployment type.

### Milestone 7 — Production hardening

- Validate backup and restore procedures around migrations.
- Test representative upgrades from all supported schema versions.
- Add migration duration and lock-contention alerts.
- Document manual repair and forward-fix procedures.
- Conduct security review of credentials, deployment agents and privileged migration operations.
- Run a staged production canary before broad rollout.

**Exit criteria:** the migration system can safely deploy a release, detect and contain failures, resume eligible environments and provide an auditable operational record.

## 18. Explicitly out of scope for the first implementation

- Replacing Alembic with Atlas.
- Introducing Bytebase as a mandatory dependency.
- Building a proprietary migration language or schema diff engine.
- Automatically downgrading production databases after arbitrary failures.
- Running large content or embedding backfills inside Alembic schema migrations.
- One PostgreSQL cluster per user by default.
- Parallel service migrations within the same user database by default.
- A general-purpose database administration platform.

These can be reconsidered if operational evidence creates a concrete need.

## 19. Open decisions to resolve during implementation

The architecture is selected, but these deployment details should be decided and recorded before production rollout:

1. **Temporal deployment:** Temporal Cloud versus self-hosted Temporal for Rosalind-managed environments; local development server for development.
2. **User-controlled execution:** exact authenticated protocol and lifecycle for a local migration agent.
3. **Cluster concurrency:** initial global and per-cluster limits, and whether capacity leases live in the control-plane database or are enforced through cluster-specific worker pools.
4. **Database roles:** exact privileges required by the migration identity, including extension installation and ownership of service schemas.
5. **Minimum supported schema:** policy for environments that remain offline for a long time.
6. **Canary policy:** cohort selection and failure thresholds for each deployment type.
7. **Baseline optimisation:** whether provisioning time ever justifies versioned baseline snapshots.

Do not block the first local implementation on all of these decisions. The first milestones can run against local disposable PostgreSQL databases and a development Temporal server.

## 20. Acceptance criteria for the complete system

The migration-management implementation is complete when:

- Every application service owns an independent Alembic migration history and version table.
- Cross-service database foreign keys are absent; application checks and reconciliation handle references.
- A release manifest declares exact target revisions and dependency ordering.
- A single immutable migrator artifact is used for canary and subsequent rollout batches.
- The migration orchestrator discovers target databases through the environment registry.
- Migrations execute in dependency order and sequentially per database by default.
- A database-level advisory lock prevents concurrent migration runners from operating on the same user database.
- Cluster-level and global concurrency are bounded.
- Temporal workflows survive worker restarts and safely resume by inspecting actual target schema state.
- One database's failure does not corrupt or automatically block unrelated databases.
- New-user provisioning uses the same migration mechanism as existing-user upgrades.
- Applications tolerate the defined schema-version skew during rolling releases.
- Large data transformations run as separate resumable workflows.
- Operators can identify, diagnose, pause and resume failed migrations.
- No user content or database secrets are exposed through workflow history, logs or control-plane migration records.

---

## 21. Technical references

- [Alembic documentation](https://alembic.sqlalchemy.org/)
- [Alembic — Cookbook](https://alembic.sqlalchemy.org/en/latest/cookbook.html)
- [Alembic — Runtime API](https://alembic.sqlalchemy.org/en/latest/api/runtime.html)
- [Temporal documentation](https://docs.temporal.io/)
- [Temporal Python SDK](https://docs.temporal.io/develop/python)
- [PostgreSQL — Explicit Locking and Advisory Locks](https://www.postgresql.org/docs/current/explicit-locking.html)
- [PostgreSQL — CREATE EXTENSION](https://www.postgresql.org/docs/current/sql-createextension.html)

These references describe the underlying tools. The fleet orchestration, release manifest, environment routing and operational policies described above are Rosalind-specific implementation responsibilities.
