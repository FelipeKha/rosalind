# ADR-003: Shared compute with per-user data and per-service database roles

- **Status:** Accepted
- **Date:** 2026-12-10
- **Scope:** Offline pipeline orchestration, identity propagation, database access

## TL;DR

One shared worker fleet processes work for every user. Every operation is scoped to
one Rosalind account and one data environment, resolved server-side from the
control registry. Each runtime service connects with its own least-privilege
PostgreSQL login role per environment; workers never use the cluster owner or a
credential that reaches every user's database. User JWTs are never stored in or
forwarded through Temporal.

## Context

The offline pipeline (source integration, content processing, indexing) runs as
shared services, but personal data lives in per-user databases and object-storage
prefixes. Sharing compute must not mean sharing personal-data access.

Previously each service resolved a user environment by substituting the database
name into one administrative connection URL. That is convenient for local
development but grants every worker access to every environment and cannot be
used in production.

## Decision

1. **Shared workers, per-user data.** No per-user pipeline deployment. Workers
   receive a trusted account/environment identity from durable orchestration and
   resolve the environment at activity execution time.
2. **Server-side resolution, fail closed.** `control.environments` is the source
   of truth. The resolver verifies ownership and lifecycle status and fails closed
   for missing, ambiguous, suspended, migrating, deleting, deleted, or unavailable
   environments. A client-supplied environment identifier can only narrow access.
3. **Per-service, per-environment roles.** The control plane provisions a login
   role for each `(environment, service)`:
   - `source_integration`: read/write `source`;
   - `content_processing`: read `source`, read/write `content`;
   - `indexing`: read `source` and `content`, read/write `indexing`;
   - `retrieval`: read-only `source`, `content`, and `indexing` for online
     retrieval;
   - `reconciliation`: read-only status queries.
   Role names, grants, and default privileges are recorded in
   `control.environment_service_credentials`; plaintext passwords live only in the
   secret store.
4. **No user tokens in orchestration.** Workers authenticate as services. Source
   access uses a per-source-account credential reference, never a user access
   token.
5. **Local-development fallback.** A `database_credential_mode=admin` setting keeps
   local development and tests working. Production must set
   `database_credential_mode=service`; the fallback is not a production option.

## Consequences

- Provisioning is a prerequisite for running the pipeline with least privilege:
  all service schemas must be migrated before roles are granted.
- Role passwords are cluster-global identities, so role names embed the
  environment id to preserve isolation.
- Secret rotation invalidates cached connections keyed by the secret reference
  and rotation version.
- The JMAP worker-credential model is recorded separately (ADR-005) and is still
  required before source integration can run least-privilege in production.
