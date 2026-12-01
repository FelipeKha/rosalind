# Rosalind — Source Integration Service

**Status:** Implementation specification  
**Initial connector:** Stalwart JMAP  
**Service boundary:** Source discovery, synchronisation, source lifecycle detection and durable handoff to downstream processing  
**Initial deployment:** Local development; designed for independently controlled per-user data environments and independently scalable connector workers

---

## 1. Purpose and scope

The Source Integration Service is the first ingestion component to implement. Its job is to maintain a reliable, incremental representation of an external source in the user's Rosalind data environment.

For the first connector, it reads email data from the user's Stalwart instance through JMAP. It discovers mailboxes and emails, performs an initial synchronisation, detects subsequent changes, captures the original message content needed by downstream processing, persists source identity and lifecycle state, and emits durable events for the next pipeline stages.

The service must make source changes observable in Rosalind without requiring repeated full imports. It must tolerate restarts, temporary source or storage failures, duplicate notifications, retries and concurrent changes made through Roundcube, IMAP or another client.

### 1.1 Responsibilities

The service owns:

- Source connection configuration and connector selection.
- JMAP session discovery and authenticated API communication.
- Initial mailbox and email synchronisation.
- Incremental synchronisation using JMAP state tokens.
- Detection of created, updated and destroyed email objects.
- Detection of mailbox creation, update and deletion.
- Tracking of mailbox membership, keywords and source metadata.
- Retrieval and durable capture of raw RFC 5322 message content when required by the ingestion policy.
- Persistence of source identifiers, source revisions, content fingerprints, sync checkpoints and source lifecycle state.
- Durable publication of downstream events using a transactional outbox.
- Reconciliation after missed notifications, stale checkpoints or source outages.
- Source connection pause, resume and disconnect behaviour.

### 1.2 Explicit non-responsibilities

The Source Integration Service must **not**:

- Parse MIME messages or interpret message bodies.
- Convert HTML to text or remove signatures/quoted replies.
- Extract PDF, DOCX, XLSX or image attachments.
- Perform OCR or generate captions.
- Create chunks or embeddings.
- Write vector indexes or perform retrieval.
- Execute RAG or call an LLM.
- Modify source messages, folders, flags or other source data.

Those responsibilities belong to downstream Content Processing and Indexing components. The Source Integration Service may retrieve a raw message or blob because that is part of source-specific I/O, but it must treat the content as opaque bytes.

### 1.3 First milestone acceptance criterion

The service is ready to hand work to Content Processing when it can reliably detect and persist email creation, metadata/content changes, mailbox moves, Trash moves, restoration and permanent destruction from Stalwart, including after worker restarts and temporary failures.

---

## 2. Architectural position

Rosalind has three logical planes:

- **Control plane:** registers users and their personal data environments, manages source connections and provides environment/service discovery.
- **Personal data plane:** stores each user's canonical resources, source sync state, object references, derived content, vectors and other persistent data.
- **Compute plane:** runs source connectors, processing workers, indexing workers, retrieval and orchestration.

The Source Integration Service runs in the compute plane. It writes to the corresponding user's personal data plane. It must not write RAG-specific data into Stalwart's database or depend on Stalwart's private PostgreSQL schema or object-store layout.

### 2.1 Initial deployment topology

```text
                  ROSALIND CONTROL PLANE
          environment registry / source configuration
                           |
                           | environment + credential reference
                           v
                  SOURCE INTEGRATION SERVICE
              connector workers + JMAP client
                           |
                  authenticated JMAP API
                           |
                           v
                    STALWART INSTANCE
                  (one per user profile)
                           |
                           v
                  USER DATA ENVIRONMENT
               +---------------------------+
               | PostgreSQL                |
               | - source account          |
               | - mailboxes               |
               | - emails                  |
               | - mailbox membership     |
               | - sync checkpoints        |
               | - tombstones              |
               | - outbox                  |
               +---------------------------+
                           |
                           | raw message object reference
                           v
               +---------------------------+
               | User object storage       |
               | - captured raw .eml       |
               +---------------------------+
                           |
                           | outbox relay
                           v
                      TEMPORAL
                           |
                           v
                CONTENT PROCESSING WORKFLOW
```

The diagram is logical. In local development, the connector worker, Temporal and the user's PostgreSQL/object storage can run on one machine. Keep their interfaces and ownership boundaries explicit so they can be deployed separately later.

### 2.2 Isolation model

Each user has an independently controlled Rosalind data environment. The connector must always resolve the correct environment before accessing data or writing records.

- Never use a global content database for multiple users.
- Never trust a user/environment identifier supplied only in an unverified event payload.
- Resolve the environment through an authenticated control-plane registration or a trusted deployment configuration.
- Keep source credentials separate from ordinary source metadata. Persist a secret reference, not a plaintext password or bearer token.
- A connector worker may process different users over time, but every database and object-store operation must be scoped to the resolved environment.
- Temporal may be shared across users when the deployment trust model permits it; workflow history must contain minimal operational identifiers, never message bodies, raw MIME bytes, attachment content or vectors.

---

## 3. Service interface and contracts

The connector should implement a source-neutral application contract, with Stalwart/JMAP as the first adapter. This prevents JMAP concepts from leaking into the generic resource lifecycle and makes future Gmail, Microsoft Graph or IMAP connectors possible.

### 3.1 Core domain concepts

| Concept | Meaning |
|---|---|
| `Source` | A provider type, such as `stalwart_jmap` |
| `SourceAccount` | One connected account in a user's Rosalind environment |
| `SourceObject` | A provider-owned object, such as a JMAP Email |
| `Mailbox` | A source container/folder and its metadata |
| `SourceChange` | A normalised change observed at the source |
| `SyncCheckpoint` | Last durably applied source state for a data type |
| `RawMessageArtifact` | Opaque raw message bytes captured for downstream processing |
| `OutboxEvent` | A durable notification that a source change has been persisted |

### 3.2 Source connector contract

The application layer should depend on a protocol similar to:

```python
from collections.abc import AsyncIterator, Sequence
from typing import Protocol


class SourceConnector(Protocol):
    async def discover(self) -> "SourceCapabilities": ...

    async def get_mailboxes(self) -> Sequence["SourceMailbox"]: ...

    async def get_changes(
        self,
        object_type: str,
        since_state: str,
    ) -> "SourceChangePage": ...

    async def get_emails(
        self,
        source_ids: Sequence[str],
    ) -> Sequence["SourceEmail"]: ...

    async def download_raw_message(
        self,
        source_email_id: str,
        blob_id: str,
    ) -> AsyncIterator[bytes]: ...
```

The exact interface can evolve, but it should express source capabilities and avoid exposing HTTP response objects or JMAP JSON structures to application/domain code.

A connector adapter is responsible for translating provider-specific response structures and errors into Rosalind's internal models.

### 3.3 Normalised source email envelope

The service should persist an email envelope, not a parsed document. A representative model is:

```python
class SourceEmail:
    source_email_id: str       # JMAP Email.id, not RFC Message-ID
    source_thread_id: str
    blob_id: str | None
    message_id: str | None    # RFC 5322 Message-ID header
    mailbox_ids: set[str]
    keywords: dict[str, bool]
    received_at: datetime | None
    sent_at: datetime | None
    size: int | None
    has_attachment: bool
    subject: str | None
    sender: list[Address]
    from_: list[Address]
    to: list[Address]
    cc: list[Address]
    bcc: list[Address]
    reply_to: list[Address]
    in_reply_to: list[str]
    references: list[str]
    preview: str | None
```

Keep the original provider payload only when useful for forward compatibility and troubleshooting. Do not make a provider JSON blob the only representation of fields needed by the product.

### 3.4 Event contracts

Events are emitted only after the corresponding source state is durably persisted in the user's PostgreSQL database.

Suggested event types:

| Event | Consumer intent |
|---|---|
| `source.email.discovered` | Capture raw message and start initial content processing |
| `source.email.content_changed` | Capture new raw content and reprocess the resource |
| `source.email.metadata_changed` | Refresh canonical metadata/search filters; no MIME extraction by default |
| `source.email.mailbox_membership_changed` | Update mailbox/Trash visibility; content remains valid |
| `source.email.destroyed` | Invalidate downstream work and start deletion workflow |
| `source.mailbox.changed` | Refresh mailbox metadata and membership interpretation |
| `source.account.disconnected` | Apply the configured retain/delete lifecycle policy |

An event envelope should contain only the fields needed to identify and process the change:

```json
{
  "event_id": "uuid",
  "event_type": "source.email.discovered",
  "environment_id": "uuid",
  "source_account_id": "uuid",
  "resource_id": "uuid",
  "source_object_id": "jmap-email-id",
  "generation": 1,
  "content_fingerprint": "sha256-or-provider-blob-reference",
  "occurred_at": "2026-12-01T12:00:00Z",
  "schema_version": 1
}
```

Do not put email subjects, addresses, body text, raw MIME content, attachment bytes or embeddings in outbox events or Temporal workflow arguments.

---

## 4. Stalwart JMAP connector

### 4.1 Session discovery

Do not hardcode JMAP API, download or event-source URLs.

1. Authenticate to the account using its configured credential.
2. Discover the JMAP session from the server's well-known/session endpoint.
3. Read the session's `apiUrl`, `downloadUrl`, `eventSourceUrl`, account information, supported capabilities and limits.
4. Verify that the account exposes the JMAP Core and Mail capabilities required by the connector.
5. Store the resolved account identifier and supported limits for the active connection/session.

The session resource is the source of truth for endpoint templates and capability discovery. Stalwart documents the JMAP API, upload/download endpoints, EventSource and WebSocket endpoints in its [JMAP overview](https://www.stalwart.email/docs/email/jmap/).

### 4.2 Read-only access

Use a dedicated source integration identity/credential with the least privileges needed to:

- Read the JMAP session and account information.
- Read mailbox objects and mailbox changes.
- Query and read email objects and email changes.
- Download raw message and body-part blobs.
- Subscribe to or consume change notifications if enabled.

Do not grant permission to create, update, move, flag, submit or destroy messages. Validate the exact Stalwart permission names against the deployed Stalwart release and test that write operations are denied.

### 4.3 JMAP methods used

The initial connector should use these JMAP methods:

| JMAP method | Purpose |
|---|---|
| `Mailbox/get` | Enumerate/read mailbox metadata |
| `Mailbox/changes` | Detect mailbox creation, updates and destruction |
| `Email/query` | Enumerate emails during initial sync, using pagination |
| `Email/get` | Fetch email metadata, IDs, mailbox membership, keywords and MIME/blob metadata |
| `Email/changes` | Detect created, updated and destroyed email objects since a saved state |
| JMAP download URL | Download the raw message blob when content capture is required |
| JMAP EventSource | Receive notifications that account state has changed |

Use JMAP request batching where it reduces round trips, while respecting the server's advertised limits. Bound `Email/get` batch sizes and concurrent blob downloads.

### 4.4 Important identifiers

Do not confuse these identifiers:

- **JMAP `Email.id`:** the provider's immutable JMAP object identifier. Use it as the source object identity within a source account.
- **JMAP `blobId`:** identifies the raw RFC 5322 message octets and is used to download the raw message.
- **RFC 5322 `Message-ID`:** a message header used for interoperability and threading. It may be absent or duplicated; it is not a primary key.
- **JMAP `threadId`:** provider thread grouping; preserve it as source metadata.
- **Internal Rosalind UUID:** stable canonical resource ID, independent of the source provider.

Use a uniqueness constraint on `(source_account_id, source_object_id)`. Preserve RFC Message-ID, In-Reply-To and References as fields, but never rely on them as the canonical key.

### 4.5 Fetching content without doing extraction

JMAP exposes a `blobId` for the raw original message. Use the `downloadUrl` template from the session to retrieve it when a source email requires content capture.

For the first implementation, prefer capturing the original RFC 5322 message as an opaque `.eml` object in the user's Rosalind object storage. This decouples downstream extraction from the source server and preserves the exact source input used for processing. The connector must not parse that content.

Recommended flow:

1. Read the email metadata and `blobId`.
2. Build the download request from the JMAP session's `downloadUrl` template; do not construct endpoint paths manually.
3. Stream bytes to a temporary/staging object while calculating SHA-256 and enforcing a configured maximum message size.
4. Finalise the object under a deterministic or content-addressed key, scoped to the user's bucket/prefix.
5. Persist the object reference, content hash, byte size and capture status.
6. Emit the corresponding `source.email.discovered` or `source.email.content_changed` event in the same PostgreSQL transaction as the metadata/checkpoint update where possible.
7. Let Content Processing parse the `.eml` object asynchronously.

Object storage and PostgreSQL do not share a transaction. Use deterministic object keys/idempotent uploads and a staging-object garbage collector for objects uploaded successfully but not referenced by a committed database row. Do not advance the JMAP checkpoint until the source change itself and a durable follow-up intent (such as a pending capture record/outbox event) have been committed.

**Retention:** raw message snapshots are copies of personal data. Their retention must be explicit, per user/environment, encrypted at rest and subject to the same source-deletion and user-deletion policies as extracted content. Do not treat the snapshot as a second authoritative mail store.

---

## 5. Synchronisation design

### 5.1 Separate checkpoints by JMAP data type

Maintain independent state tokens for at least:

- `Email` state.
- `Mailbox` state.

Do not assume that one JMAP state token can be reused for every data type. Persist the account ID and object type with each checkpoint.

Suggested record:

```text
source_sync_states
- id
- source_account_id
- object_type              # Email / Mailbox
- state_token
- last_successful_sync_at
- sync_status
- last_error_code
- updated_at

UNIQUE(source_account_id, object_type)
```

### 5.2 Initial synchronisation

Initial synchronisation must handle changes that occur while a large mailbox is being enumerated.

Recommended sequence:

1. Discover the JMAP account and fetch current Mailbox metadata/state.
2. Fetch the current Email state token (`S0`).
3. Enumerate all emails with `Email/query`, using bounded pages (`position`/`limit`) and the query state returned by JMAP.
4. For each page, fetch source metadata in bounded `Email/get` batches.
5. Upsert canonical email identity and mailbox membership idempotently.
6. Record durable raw-message capture work for each email that needs content ingestion.
7. Commit page progress and corresponding outbox events.
8. After enumeration, call `Email/changes` starting from `S0` and drain all changes until `hasMoreChanges` is false. This catches changes that happened during the initial enumeration.
9. Commit the final Email state token only after all changes in that page are durably applied.
10. Complete initial sync and start normal incremental sync.

If the worker crashes during enumeration, resume from persisted initial-sync progress where possible. If query state or pagination cannot be resumed safely, restart the enumeration; upserts and event deduplication must make this safe.

Do not infer permanent deletion solely because a resource was not seen in one partial or interrupted query scan. Use explicit `Email/changes` destruction records or a completed reconciliation procedure.

### 5.3 Incremental synchronisation

For each source account:

1. Load the last committed `Email` state token.
2. Call `Email/changes` with `sinceState`.
3. Handle `created`, `updated` and `destroyed` IDs.
4. Fetch current metadata for `created` and `updated` IDs through `Email/get`.
5. For `created`, persist canonical identity and create raw-message capture intent.
6. For `updated`, compare the fields relevant to Rosalind (especially `mailboxIds`, `keywords`, `blobId` and source metadata) with the persisted values.
7. If only mailbox membership or keywords changed, update metadata and emit a metadata/lifecycle event; do not re-extract unchanged content.
8. If the content blob/reference changed, create a new content generation and raw-message capture intent.
9. For IDs in `destroyed`, write a tombstone and deletion event; do not attempt `Email/get` on an object that has been destroyed.
10. In one local PostgreSQL transaction, persist all applicable changes, outbox events and the returned `newState` checkpoint for that page.
11. If `hasMoreChanges` is true, continue from the returned state until caught up.

If an `Email/get` response reports an object as not found while it was returned as created/updated, treat this as a race with a concurrent source deletion. Do not silently drop it. Reconcile from the current state and ensure a tombstone is eventually recorded.

### 5.4 Mailbox synchronisation

Use `Mailbox/get` for the initial mailbox inventory and `Mailbox/changes` for incremental mailbox changes.

Persist source mailbox ID, name, role/attributes where available, parent relationship, sort order and source lifecycle state. Keep mailbox records separate from emails and keep email/mailbox membership as a separate relationship.

Mailbox changes should not trigger MIME extraction. They may change display metadata, mailbox hierarchy or the interpretation of a mailbox as Trash/Archive/Junk.

The connector must not hardcode a mailbox name such as `Trash` as a universal semantic. Use JMAP mailbox roles/attributes where exposed, with an explicit provider-specific fallback when necessary.

### 5.5 Push notifications and polling

Use JMAP EventSource (Server-Sent Events) as the preferred low-latency notification mechanism where it is reliable in the deployment. The session advertises the EventSource URL template.

Push notifications are **hints that source state may have changed**, not the change log. On a notification, the connector runs `Email/changes` and/or `Mailbox/changes` from its saved checkpoints. Do not trust the notification payload as the only evidence of the full change set.

Requirements:

- Reconnect after network interruption.
- Use the JMAP EventSource protocol's event ID/Last-Event-ID behaviour when supported.
- Coalesce bursts of notifications into one sync request.
- Keep a periodic polling/reconciliation fallback even when push is enabled.
- Treat duplicate and out-of-order notifications as harmless.

Start with EventSource; do not implement EventSource, WebSocket and Web Push simultaneously unless a real deployment requirement justifies it.

### 5.6 State expiry and resynchronisation

The source may no longer be able to calculate changes from an old state token. The connector must recognise the relevant JMAP error (for example, `cannotCalculateChanges`) and enter a controlled reconciliation/full-resync path.

Resynchronisation requirements:

- Do not delete canonical data just because the state token expired.
- Perform a full inventory scan and compare source identities.
- Apply discovered creates/updates idempotently.
- Use explicit source destruction evidence or a completed, validated inventory reconciliation before tombstoning absent objects.
- Record a reconciliation run ID and completion status.
- Keep the previous checkpoint and reconciliation evidence for diagnostics until the new baseline is committed.

---

## 6. Email lifecycle semantics

The connector must distinguish mailbox membership changes from destruction of the email object.

Stalwart's documented behaviour is important here: a JMAP email can belong to multiple mailboxes; moving a message to Trash is normally a mailbox membership change, while `Email/set` destruction removes the email from all mailboxes. Stalwart clients commonly implement the user-facing Trash action by moving the message to the Trash mailbox. See [Stalwart: Mail](https://www.stalwart.email/docs/email/jmap/mail/) and [Stalwart: Mailboxes, messages and flags](https://stalw.art/docs/email/mail-model/).

### 6.1 Lifecycle mapping

| Source operation | Rosalind treatment | Reprocess content? |
|---|---|---:|
| New email | Create canonical resource; request raw capture | Yes |
| Mailbox move | Update `email_mailboxes` | No |
| Add/remove keyword or flag | Update source metadata | No |
| Archive | Update membership/role state; keep content | No |
| Move to Trash | Mark trashed/hidden according to product policy; preserve content | No |
| Restore from Trash | Restore normal visibility; reuse existing content | No, unless missing/stale |
| Permanent destruction | Tombstone immediately; schedule downstream purge | No |
| Source unavailable | Mark connection/source state unavailable; do not assume deletion | No |
| Disconnect source | Apply explicit retain-or-delete user policy | Depends on policy |

### 6.2 Recommended email state model

Keep lifecycle state separate from mailbox membership and processing state.

```text
email_source_status:
    ACTIVE
    TRASHED
    DELETED
    SOURCE_UNAVAILABLE

capture_status:
    NOT_REQUIRED
    PENDING
    CAPTURED
    FAILED

processing_status:
    NOT_STARTED
    PROCESSING
    COMPLETED
    FAILED
```

The Source Integration Service owns `email_source_status` and `capture_status`. It may record downstream processing status for operational visibility, but it must not own extraction/indexing state transitions.

### 6.3 Tombstone and deletion flow

On explicit source destruction:

1. In a PostgreSQL transaction, mark the canonical email deleted or write a durable tombstone.
2. Increment the resource generation so all earlier capture/processing/indexing work becomes stale.
3. Insert `source.email.destroyed` into the outbox.
4. Commit the transaction and the relevant JMAP checkpoint together.
5. Retrieval must exclude the email immediately based on canonical lifecycle state, even before downstream cleanup completes.
6. A downstream deletion workflow removes raw snapshots, extracted content, chunks, embeddings and other derived data according to the user's deletion policy.
7. Retain only minimal tombstone/audit data required for correctness and operational evidence; apply explicit retention to this data too.

### 6.4 Prevent stale work from resurrecting deleted data

Every source email has a monotonically increasing `generation` (or equivalent revision). Every raw capture request/event includes the expected generation.

Before finalising an uploaded raw object or emitting a content-ready event, check that:

- The email is still active.
- The current generation matches the request.
- The expected source `blobId`/content fingerprint still matches.

If the email has been deleted or updated since the activity began, discard the stale result and schedule cleanup of any unreferenced object. Downstream workers must apply the same generation check before committing chunks or vectors.

### 6.5 Source disconnection

Disconnecting a source is not equivalent to deleting all previously synchronised data. Support an explicit policy:

- **Retain:** stop synchronising, keep the user's existing Rosalind data.
- **Delete:** start a controlled source-data deletion workflow and remove all synchronised and derived representations.

A revoked or expired credential should set the source connection to an error/reauthentication state, not tombstone all resources.

---

## 7. Persistence model

The first service requires only a subset of the full Rosalind schema. Avoid designing every future RAG table inside this service.

### 7.1 Tables owned or written by Source Integration

#### `source_accounts`

```text
id                      UUID primary key
source_type             TEXT              # stalwart_jmap
account_name            TEXT              # internal display/reference only
endpoint_reference      TEXT              # resolved/configured endpoint reference
credential_secret_ref   TEXT              # secret manager reference, not secret value
provider_account_id     TEXT
connection_status       TEXT              # active / paused / error / disconnected
created_at              TIMESTAMPTZ
updated_at              TIMESTAMPTZ
```

Do not store access tokens or passwords in plaintext in this table. Keep secrets in a secrets manager or protected deployment secret store and store only a reference.

#### `source_sync_states`

```text
id                      UUID primary key
source_account_id       UUID references source_accounts
object_type             TEXT              # Email or Mailbox
state_token             TEXT
initial_sync_status     TEXT
initial_sync_cursor     JSONB nullable
last_successful_sync_at TIMESTAMPTZ nullable
last_error_code         TEXT nullable
updated_at              TIMESTAMPTZ
UNIQUE(source_account_id, object_type)
```

`initial_sync_cursor` is for resuming a paginated inventory scan. Keep the opaque JMAP state token separate from local page progress.

#### `mailboxes`

```text
id                      UUID primary key
source_account_id       UUID references source_accounts
source_mailbox_id       TEXT
name                    TEXT
parent_source_id        TEXT nullable
role                    TEXT nullable
attributes              JSONB
source_status           TEXT
source_updated_at       TIMESTAMPTZ nullable
created_at              TIMESTAMPTZ
updated_at              TIMESTAMPTZ
UNIQUE(source_account_id, source_mailbox_id)
```

#### `emails`

```text
id                      UUID primary key
source_account_id       UUID references source_accounts
source_email_id         TEXT
source_thread_id        TEXT nullable
source_blob_id          TEXT nullable
rfc_message_id          TEXT nullable
source_fingerprint      TEXT nullable
source_status           TEXT              # active / trashed / deleted / unavailable
source_generation       BIGINT
subject                 TEXT nullable
sent_at                 TIMESTAMPTZ nullable
received_at             TIMESTAMPTZ nullable
size_bytes              BIGINT nullable
has_attachment          BOOLEAN
keywords                JSONB
source_metadata         JSONB
raw_object_key          TEXT nullable
raw_sha256              TEXT nullable
raw_capture_status      TEXT
source_created_at       TIMESTAMPTZ nullable
source_updated_at       TIMESTAMPTZ nullable
deleted_at              TIMESTAMPTZ nullable
created_at              TIMESTAMPTZ
updated_at              TIMESTAMPTZ
UNIQUE(source_account_id, source_email_id)
```

Participant fields can either be stored in dedicated participant tables now or added in the canonical resource module. The connector should at least retain participant metadata from JMAP so downstream canonicalisation can consume it.

#### `email_mailboxes`

```text
email_id                UUID references emails
mailbox_id              UUID references mailboxes
created_at              TIMESTAMPTZ
PRIMARY KEY(email_id, mailbox_id)
```

This relationship is essential: mailbox membership can change without changing email identity or content.

#### `deletion_tombstones`

```text
id                      UUID primary key
source_account_id       UUID
resource_id             UUID
source_object_id        TEXT
resource_generation     BIGINT
reason                  TEXT
source_state_token      TEXT nullable
deleted_at              TIMESTAMPTZ
purge_status            TEXT              # pending / completed / failed
last_error              TEXT nullable
```

A tombstone is durable evidence of the deletion and prevents a delayed activity from restoring stale data.

#### `outbox_events`

```text
id                      UUID primary key
event_type              TEXT
aggregate_type          TEXT
aggregate_id            UUID
aggregate_generation    BIGINT nullable
payload                 JSONB
created_at              TIMESTAMPTZ
published_at             TIMESTAMPTZ nullable
attempt_count           INTEGER
last_error              TEXT nullable
```

Index pending events by `published_at` and `created_at`. Use stable event IDs and idempotent downstream workflow starts.

### 7.2 Database transactions

For each JMAP change page, use one local database transaction to:

- Upsert mailbox/email metadata.
- Apply mailbox membership changes.
- Apply source lifecycle changes/tombstones.
- Insert corresponding outbox events.
- Advance the relevant state token to the page's returned `newState`.

Do not advance the checkpoint if the corresponding change records and outbox events have not committed.

Object storage is not part of this transaction. Use idempotent staged uploads and orphan cleanup as described above.

---

## 8. Temporal orchestration

Temporal is the production workflow orchestrator. It coordinates source synchronisation and durable retries; it is not the source of truth for email state.

### 8.1 Workflows

#### `SourceAccountWorkflow`

One long-running workflow per connected source account.

Responsibilities:

- Run initial sync once.
- Respond to JMAP push notifications/signals.
- Trigger incremental sync after a notification or polling timer.
- Periodically reconcile state.
- Pause/resume sync.
- Handle credential/authentication failures and source disconnection.

Use a deterministic workflow ID such as `source-account:{source_account_id}`. Ensure only one account synchronisation workflow is active for a given source account.

#### `InitialEmailSyncWorkflow`

A bounded child workflow that:

- Captures a base Email state token.
- Enumerates all emails in pages.
- Persists each page idempotently.
- Creates raw-message capture intents.
- Drains `Email/changes` from the base state to catch concurrent changes.
- Marks initial sync complete when caught up.

#### `IncrementalSyncWorkflow` or bounded sync activity

Processes one or more pages of `Email/changes` and `Mailbox/changes`, committing each page's changes and checkpoint. Keep the unit of work bounded so retries do not replay an unbounded account history.

#### `SourceReconciliationWorkflow`

Runs on a schedule or after a state-token error. It validates source inventory against canonical source IDs without treating an incomplete scan as proof of deletion.

### 8.2 Activities

Typical Activities:

- `DiscoverJmapSession`
- `GetMailboxInventory`
- `GetMailboxChanges`
- `GetEmailState`
- `QueryEmailPage`
- `GetEmailsById`
- `DownloadRawMessage`
- `PersistMailboxPage`
- `ApplyEmailChangesPage`
- `CaptureRawMessageObject`
- `DispatchOutboxEvents`

External network requests, PostgreSQL operations and object-store operations belong in Activities, not Workflow code.

### 8.3 Task queues

Start with a small number of queues:

- `source-jmap-io`: JMAP requests and downloads.
- `source-persistence`: database writes and outbox dispatch.

Do not introduce a separate queue for every method. Use bounded concurrency and separate source API calls from large blob downloads if their resource/latency profiles justify separate capacity.

### 8.4 Workflow payload discipline

Pass only source account IDs, internal resource IDs, JMAP object IDs, generation numbers, state tokens, pagination cursors and object references. Never pass message content or credentials in workflow arguments.

Long-running workflows must keep their histories bounded. Use Continue-As-New or an equivalent pattern when execution history grows beyond an operational threshold.

---

## 9. Reliability and failure handling

### 9.1 Idempotency

The same JMAP change may be observed more than once because of retries, notification duplicates or process restarts. Every operation must be safe to repeat.

Use:

- Unique `(source_account_id, source_email_id)` constraints.
- Unique `(source_account_id, source_mailbox_id)` constraints.
- Idempotent mailbox membership upserts/deletes.
- Stable outbox event IDs or event deduplication keys.
- Deterministic raw object keys or a durable capture record.
- Resource generation and content fingerprint checks.
- Idempotent deletion/tombstone operations.

### 9.2 Retry policy

Retry transient errors with exponential backoff and jitter:

- Network timeout/reset.
- HTTP 429 or rate limiting (honour `Retry-After` when supplied).
- HTTP 5xx.
- Temporary PostgreSQL/object-store outage.
- Temporary JMAP service unavailability.

Do not retry indefinitely without classification. Authentication/authorization errors should pause the source and request reauthentication or configuration repair. Invalid request/schema errors should surface as connector defects. A single malformed message should not block an entire account sync forever; persist a per-resource capture failure and retry/alert under a bounded policy.

### 9.3 Checkpoint correctness

A checkpoint is the statement: *all source changes up to this JMAP state have been durably represented in Rosalind, and all required follow-up work has a durable record.*

The connector must never persist an advanced checkpoint before:

- Canonical metadata changes are committed.
- Mailbox membership changes are committed.
- Tombstones are committed.
- Corresponding outbox/capture intents are committed.

### 9.4 Rate limits and resource bounds

- Respect JMAP session limits and server capabilities.
- Use bounded `Email/get` batches.
- Use bounded raw message download concurrency.
- Stream blob downloads; do not buffer unbounded messages in memory.
- Enforce configured maximum message size.
- Apply request timeouts and cancellation.
- Coalesce push notifications during a running sync.
- Avoid overlapping full and incremental sync for the same source account.

### 9.5 Object-store consistency

A successful object upload may be followed by a failed PostgreSQL commit. Use a staging prefix or deterministic key and maintain a cleanup process for objects not referenced by committed rows after a safe grace period. A database row must never claim a raw object is available before the object has been durably finalised.

---

## 10. Security and privacy requirements

The connector processes highly sensitive personal data. Apply the same security expectations as the rest of the Rosalind personal data plane.

- Use read-only source credentials and verify denied writes in tests.
- Store secrets in a secrets manager or protected deployment secret store; never log them.
- Use TLS for remote JMAP connections.
- Encrypt raw message objects and database backups at rest.
- Use per-user object-store buckets/prefixes and environment-scoped database access.
- Validate environment/source-account ownership for every workflow and event.
- Do not log email bodies, headers, addresses, subjects, raw payloads, download URLs containing credentials, or attachment data.
- Treat message metadata and raw MIME as untrusted input.
- Enforce download size and timeout limits.
- Restrict worker access to only the user's target environment and required storage operations.
- Audit source connection creation, credential rotation, disconnect, retention-policy changes and deletion requests.
- Propagate source destruction and user deletion to raw snapshots and all later derived representations.

Read-only enforcement must be implemented by source permissions where possible, not just by convention in the Python connector.

---

## 11. Observability and operations

### 11.1 Metrics

At minimum, expose:

| Metric | Purpose |
|---|---|
| `source_sync_lag_seconds` | Delay between source change and Rosalind observation |
| `source_sync_runs_total` | Sync runs by source and outcome |
| `source_sync_changes_total` | Created/updated/destroyed objects processed |
| `source_sync_checkpoint_age_seconds` | Age of last committed checkpoint |
| `source_sync_backlog` | Pending pages or source changes |
| `source_raw_capture_total` | Raw message captures by outcome |
| `source_raw_capture_bytes_total` | Captured message volume |
| `source_raw_capture_latency_seconds` | Capture performance |
| `source_connector_errors_total` | Errors by provider/error class |
| `source_outbox_pending` | Pending downstream events |
| `source_reconciliation_total` | Reconciliation outcomes |
| `source_deletion_propagation_seconds` | Time from source destruction to downstream purge confirmation |

Avoid high-cardinality labels such as email IDs, mailbox IDs or email addresses in metrics.

### 11.2 Structured logs and traces

Include:

- Environment/source-account internal ID (or an appropriately pseudonymised identifier).
- Workflow ID, activity ID and sync-run ID.
- JMAP method name and result/error class.
- Page size, change counts and state-transition outcome.
- Raw capture status, byte count and hash where permitted.

Do not include message subjects, sender/recipient addresses, bodies or credentials in ordinary logs.

### 11.3 Operational controls

Provide operator/product controls to:

- Start initial sync.
- Pause/resume a source account.
- Trigger incremental sync now.
- Trigger a reconciliation.
- Retry failed raw captures.
- View checkpoint age and sync health.
- Disconnect a source with an explicit retain/delete choice.
- Inspect failed resources without exposing content unnecessarily.

---

## 12. Testing strategy

### 12.1 Unit tests

Test:

- Mapping of JMAP Email and Mailbox records to internal models.
- Identity and fingerprint generation.
- Mailbox role/Trash interpretation.
- Change-page handling for created, updated and destroyed IDs.
- Lifecycle state transitions.
- Idempotent upserts and outbox event generation.
- Checkpoint transaction rules.
- Error classification and retry decisions.

### 12.2 Stalwart integration tests

Run a real Stalwart test instance and exercise changes through multiple interfaces where possible (JMAP, IMAP and the existing Roundcube client). Verify that the connector observes source changes regardless of which supported protocol made them.

Test at minimum:

1. Initial sync of multiple mailboxes and a large email set.
2. New message delivery.
3. Message moved between mailboxes.
4. Message moved to Trash.
5. Message restored from Trash.
6. Read/unread and keyword changes.
7. Permanent deletion via JMAP destruction.
8. Permanent deletion after Trash auto-expunge.
9. Mailbox creation, rename, hierarchy change and deletion.
10. Push notification received and missed.
11. Connector restart during pagination.
12. Temporary source outage and recovery.
13. Expired/invalid JMAP state token and full reconciliation.
14. Source credential revocation and reauthentication.

### 12.3 Failure and race-condition tests

- Duplicate JMAP notifications.
- Duplicate `Email/changes` processing.
- Worker crash before DB commit.
- Worker crash after DB commit but before workflow signal.
- Outbox relay unavailable, then restored.
- Raw object upload succeeds but DB transaction fails.
- Email is permanently deleted while raw capture is in progress.
- Email generation changes while a download is in progress.
- Source email disappears between `Email/changes` and `Email/get`.
- Old raw-capture activity completes after a tombstone is committed.

Expected invariant: no stale processing activity can make a deleted or superseded source resource active again.

### 12.4 Acceptance criteria

The first service is complete when:

- Initial sync is resumable and idempotent.
- Incremental sync applies JMAP changes from durable checkpoints.
- Mailbox changes and email changes are tracked independently.
- New email metadata is persisted and raw content capture is durably scheduled/completed according to policy.
- Mailbox moves and keyword changes do not cause unnecessary content reprocessing.
- Trash and permanent deletion are distinguished correctly.
- Source destruction creates a tombstone and durable downstream deletion event.
- Missed push notifications are repaired by polling/reconciliation.
- A source restart or worker crash does not require restarting a full import.
- No source write operation is performed by the connector.
- Logs, metrics and workflow payloads do not expose personal message content.

---

## 13. Implementation sequence

### Milestone 1 — Contracts and persistence

- Define `Source`, `SourceAccount`, `SourceEmail`, `SourceMailbox`, `SourceChange` and checkpoint contracts.
- Define the first Alembic migrations for source accounts, mailboxes, emails, memberships, sync state, tombstones and outbox.
- Define environment resolution and secret-reference handling.
- Add uniqueness and foreign-key constraints.

**Exit condition:** canonical source identity and sync state can be persisted for one test user/environment.

### Milestone 2 — JMAP client and read-only connector

- Implement session discovery and capability validation.
- Implement authenticated JMAP request batching.
- Implement `Mailbox/get`, `Mailbox/changes`, `Email/query`, `Email/get` and `Email/changes`.
- Implement bounded paging and request/download limits.
- Configure a least-privilege Stalwart integration credential.

**Exit condition:** the connector can read a test account and map source responses to internal contracts without writing to Stalwart.

### Milestone 3 — Initial synchronisation

- Capture the base Email state.
- Enumerate mailboxes and emails.
- Persist each page idempotently.
- Track initial-sync progress.
- Drain changes since the base state.
- Commit checkpoints with canonical rows and outbox events.

**Exit condition:** a full import can be interrupted/restarted without duplicate canonical emails or lost changes.

### Milestone 4 — Incremental synchronisation

- Implement `Email/changes` processing.
- Implement `Mailbox/changes` processing.
- Detect metadata-only changes versus content changes.
- Implement explicit tombstones for destroyed emails.
- Implement source state-token recovery and full reconciliation.

**Exit condition:** create, update, move, Trash, restore and destroy operations are correctly reflected in Rosalind.

### Milestone 5 — Raw message capture and outbox delivery

- Download raw message blobs from the JMAP session's download URL template.
- Stream to the user's object storage.
- Record byte size, SHA-256 and object key.
- Implement staged-object cleanup.
- Publish durable downstream events through the outbox relay.

**Exit condition:** Content Processing can retrieve an immutable raw message snapshot from the user's Rosalind data environment without calling Stalwart again.

### Milestone 6 — Temporal integration and push notifications

- Implement `SourceAccountWorkflow` and bounded initial/incremental sync workflows.
- Implement JMAP EventSource listener and signal handling.
- Add periodic polling and reconciliation schedules.
- Add pause/resume/disconnect controls.
- Add metrics, structured logs and alerts for stale checkpoints and failed syncs.

**Exit condition:** the service continuously synchronises an account and recovers after worker, network and source failures.

---

## 14. Decisions and open questions

### Decisions for v1

| Topic | Decision |
|---|---|
| First source | Stalwart |
| Protocol | JMAP |
| Source of truth | Stalwart remains authoritative for email/mailbox state |
| Per-user isolation | One independent Rosalind data environment per user |
| Source database access | Use JMAP; do not read Stalwart's internal database |
| Source permissions | Read-only integration identity |
| Canonical persistence | User's PostgreSQL database |
| Raw message capture | Capture opaque RFC 5322 message snapshots in the user's object storage for downstream processing, under explicit retention/deletion policy |
| Sync mechanism | JMAP state-based changes; EventSource signal plus periodic polling/reconciliation |
| Orchestration | Temporal |
| Event handoff | Transactional outbox |
| Extraction and indexing | Out of scope for this service |

### Decisions to confirm during implementation

1. **Raw message retention:** retain raw `.eml` snapshots indefinitely until source deletion, or remove after downstream extraction and keep only canonical extracted content? The implementation should support a configurable policy; choose the initial default before production data is ingested.
2. **Large-message handling:** define the maximum raw message size and whether unusually large messages are skipped, separately handled or captured with a streaming/object-store strategy.
3. **Trash search policy:** whether trashed emails are excluded from normal search but available in a dedicated Trash view, or excluded from all retrieval until restored.
4. **Disconnect policy:** default user experience for retaining or deleting previously synchronised data when a source is disconnected.
5. **Push deployment:** whether the connector worker maintains a persistent JMAP EventSource connection or whether push is handled by a separate lightweight listener. Start with one implementation and split only if connection scale warrants it.
6. **Control-plane integration:** exact API/event contract for resolving a user's data environment and credential secret reference.

---

## 15. Technical references

The connector should implement the protocol rather than depend on undocumented Stalwart internals.

- [RFC 8620 — The JSON Meta Application Protocol (JMAP)](https://www.rfc-editor.org/rfc/rfc8620.html): session discovery, method calls, state changes, push notifications and download URL templates.
- [RFC 8621 — The JSON Meta Application Protocol (JMAP) for Mail](https://www.rfc-editor.org/rfc/rfc8621.html): Email and Mailbox objects, `Email/query`, `Email/get`, `Email/changes`, body parts, blob IDs and mailbox membership.
- [Stalwart — JMAP for Mail](https://www.stalwart.email/docs/email/jmap/mail/): Stalwart's JMAP mail behaviour and methods.
- [Stalwart — JMAP overview](https://www.stalwart.email/docs/email/jmap/): endpoints, session discovery, capabilities, download and EventSource endpoints.
- [Stalwart — Mailboxes, messages and flags](https://stalw.art/docs/email/mail-model/): mailbox membership, Trash behaviour and destruction semantics.

The source connector should be tested against the exact Stalwart release used by Rosalind. The RFC defines the protocol contract; Stalwart-specific permissions, limits, server configuration and any provider-specific behaviour must be verified against that deployed version.
