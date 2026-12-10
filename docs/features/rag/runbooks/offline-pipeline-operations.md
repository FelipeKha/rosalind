# Runbook — Offline pipeline operations

Operational guide for the source → content → indexing pipeline. All diagnostics
use opaque identifiers only; never paste email bodies, subjects, addresses,
attachment text, tokens, or credentials into tickets or logs.

## Metrics

Each worker exposes Prometheus metrics when `*_METRICS_ENABLED=true`.

| Service | Env prefix | Default port | Namespace |
|---|---|---|---|
| source integration | `ROSALIND_SI_` | 9101 | `rosalind_source_integration_` |
| content processing | `ROSALIND_CP_` | 9102 | `rosalind_content_processing_` |
| indexing | `ROSALIND_IDX_` | 9103 | `rosalind_indexing_` |

Outbox metrics per service namespace:

- `<ns>_outbox_claimed_total` — events claimed for dispatch.
- `<ns>_outbox_published_total` — events dispatched successfully.
- `<ns>_outbox_failed_total` — dispatch attempts scheduled for retry.
- `<ns>_outbox_quarantined_total{reason}` — events made terminal; `reason` is
  one of `invalid_event`, `max_attempts`, `other`.

## Alerts

| Alert | Condition | Meaning / action |
|---|---|---|
| Outbox quarantined | `increase(<ns>_outbox_quarantined_total[15m]) > 0` | `invalid_event` is usually contract drift or a malformed producer; `max_attempts` is usually a sustained downstream/Temporal outage or bad credentials. Inspect the row's `last_error_code` and fix the cause, then clear `terminal_at`/`next_attempt_at` to retry. |
| Outbox retries | `rate(<ns>_outbox_failed_total[5m])` sustained above baseline | Transient PostgreSQL/Temporal/S3/JMAP issue, or invalid credentials causing non-retryable activity failures. |
| Outbox backlog | SQL below returns a growing count or old oldest age | Dispatcher not running, worker crash-looping, or lease stuck. Check worker health and Temporal task queues. |
| Workflow failures | Temporal namespace metrics / UI show repeated failures for a workflow type | Check activity failure `type` (non-retryable types fail fast). |
| Environment resolution | activity fails with `EnvironmentNotFoundError`/`EnvironmentNotActiveError`/`EnvironmentNotOwnedError` | Suspended/migrating/deleted environment or ownership mismatch. Do not retry blindly; resolve lifecycle first. |
| Invalid credentials | JMAP/content/DB auth failures | Rotate/repair the credential; activity is non-retryable until fixed. |

### Outbox backlog query (per user database)

```sql
SELECT count(*) AS pending,
       min(created_at) AS oldest,
       min(next_attempt_at) AS next_due
FROM <schema>.outbox_events
WHERE published_at IS NULL
  AND terminal_at IS NULL;
```

Run `source`, `content`, and `indexing` variants against the affected
environment's database with the service's read-only role.

## Retry classification

- **Retryable** (Temporal default, bounded): network timeouts, transient
  PostgreSQL/S3 failures, `TransientEmbeddingError`, transient Temporal client
  errors.
- **Non-retryable** (fail fast, alert): environment not found/not active/not
  owned, invalid JMAP credentials, unsupported JMAP capability/protocol,
  missing sync checkpoint, over-limit raw message, non-transient embedder errors.
- **Stale work** (not an error): an activity whose generation/content hash no
  longer matches returns `skipped`/`stale` and commits nothing.
- **Invalid events**: quarantined at dispatch with `last_error_code=invalid_event`.

## Common procedures

### Quarantined outbox event
1. Find the row: `SELECT id, event_type, attempt_count, last_error_code, last_error FROM <schema>.outbox_events WHERE terminal_at IS NOT NULL;`
2. Fix the cause (contract version, missing identifier, downstream outage).
3. Re-arm: `UPDATE <schema>.outbox_events SET terminal_at = NULL, next_attempt_at = now(), attempt_count = 0 WHERE id = '<id>';`
4. The next `dispatch_outbox` activity will re-claim it.

### Stuck lease
A dispatcher crash leaves `lease_expires_at` in the future. After it passes, the
row is reclaimable automatically. To force: `UPDATE ... SET lease_expires_at = now() WHERE id = '<id>';`

### Source sync not progressing
1. `GET /api/sync/status` → workflow status (`running`, `completed`, `failed`).
2. Inspect the `SourceAccountWorkflow` history in Temporal for the failing
   activity `type`.
3. If `EnvironmentNotActiveError`, fix the environment lifecycle; if
   `JmapAuthError`, repair/rotate the source credential.
4. Resume by re-starting `POST /api/sync/start` after the fix.

### Reprocessing
`POST /api/reprocess {migration_id, activate, batch_size}` starts
`ReprocessEnvironmentWorkflow` on the maintenance queue. It reindexes persisted
content then optionally activates profiles. Never triggered by a deployment.

## Privacy guardrails
- Metrics labels stay bounded (`reason` only); never add account/environment/
  resource/email labels.
- Logs may carry opaque ids, workflow/activity ids, generation, content hash,
  profile ids, and error categories — never content or credentials.
