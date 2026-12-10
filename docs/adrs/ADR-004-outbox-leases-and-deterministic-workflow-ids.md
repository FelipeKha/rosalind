# ADR-004: At-least-once outbox delivery with leases and deterministic workflow ids

- **Status:** Accepted
- **Date:** 2026-12-10
- **Scope:** Offline pipeline event dispatch (source, content, indexing)

## TL;DR

Pipeline stages communicate through a transactional outbox. Delivery is
at-least-once: dispatchers claim bounded batches with row leases (`FOR UPDATE
SKIP LOCKED`), start downstream Temporal workflows with deterministic business-key
ids, treat an already-started matching workflow as successful duplicate delivery,
and quarantine events that cannot ever be dispatched instead of retrying forever.
There is no distributed transaction between PostgreSQL and Temporal.

## Context

Each service commits its data change and an outbox row in one transaction. A relay
publishes the row by starting the next stage's workflow. The previous relay
selected pending rows without claiming them, and did not handle an
`AlreadyStarted` workflow start. A crash after Temporal accepted a start but before
the outbox row was marked published therefore caused an infinite retry loop: the
redelivered event raised `WorkflowAlreadyStartedError`, was marked failed, and
stayed pending. Malformed events had the same problem.

## Decision

1. **Leases and safe claiming.** Each `outbox_events` table gains
   `next_attempt_at`, `locked_at`, `locked_by`, `lease_expires_at`,
   `terminal_at`, and `last_error_code`. Dispatchers claim due, unclaimed rows with
   `SELECT … FOR UPDATE SKIP LOCKED`, set a lease, and commit only after dispatch
   resolves each event. A crashed dispatcher's lease expires and the row is
   reclaimable.
2. **Bounded retries with backoff.** Transient publish failures increment the
   attempt count and set `next_attempt_at` with exponential backoff (bounded by a
   maximum interval). After the attempt cap the event is quarantined (terminal).
3. **Deterministic failures are terminal.** Events that fail schema validation or
   lack required identifiers are quarantined immediately with a safe error code;
   they are never retried.
4. **Deterministic workflow ids.** Downstream workflow ids derive from stable
   business keys where available (for example
   `process-email:{source_account_id}:{resource_id}:{generation}` and
   `index-content:{source_account_id}:{resource_id}:{generation}:{content_id}`),
   falling back to the event id. This makes duplicate dispatch a no-op.
5. **Already-started is success.** `WorkflowAlreadyStartedError` is treated as
   successful duplicate delivery; the outbox row is marked published.
6. **Mark published last.** A row is marked published only after Temporal accepts
   the start (or a duplicate is positively identified).
7. **Maintenance queue for backfills.** Reindex/activate/reconcile/reprocess run on
   a separate `maintenance` task queue so historical work cannot starve new-mail
   processing.

## Consequences

- Consumers remain idempotent; the database generation/profile uniqueness
  constraints are the final guard.
- Outbox backlog, oldest-event age, retry counts, and quarantine counts are the
  operational signals for stuck dispatch.
- Workflow identity is business-derived, so a reprocessing migration must include
  the migration/profile discriminator in its workflow id
  (`reprocess:{environment_id}:{migration_id}`).
- Code deployment alone never triggers reprocessing; it must be explicitly
  requested.
