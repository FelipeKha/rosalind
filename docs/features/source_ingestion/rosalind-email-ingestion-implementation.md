# Rosalind — Email Ingestion, Processing and Retrieval Implementation

**Status:** Implementation blueprint based on the architecture decisions discussed on 1 December 2026  
**Scope:** First production-oriented email ingestion and indexing capability, forming the foundation for the email RAG system  
**Initial source:** Stalwart, accessed through JMAP  
**Initial deployment:** Local development, designed to evolve into independently deployable compute and per-user data environments

---

## 1. Executive summary

Build Rosalind's ingestion system as a **modular application with independently scalable worker deployments**, not as a large collection of microservices. Separate source synchronisation, content processing, indexing and retrieval by responsibility. Keep MIME parsing, normalisation, chunking and embedding as modules and worker activities rather than creating a network service for every transformation.

The recommended initial technology direction is:

| Concern | Recommendation |
|---|---|
| Source integration | Stalwart JMAP connector |
| Canonical data | PostgreSQL, one independent Rosalind database per user/environment |
| Vector persistence and search | pgvector in the same PostgreSQL environment |
| Lexical search | PostgreSQL full-text search (`tsvector`) |
| Binary/object storage | SeaweedFS / S3-compatible storage, with explicit caching policy |
| Workflow orchestration | Temporal |
| Reliable event handoff | Transactional outbox |
| Processing language and API | Python and FastAPI |
| Embedding model | BGE-M3 as the initial candidate, behind an abstraction |
| Migrations | Alembic |
| Tests | pytest: unit, integration, lifecycle and retrieval evaluation |

**Core principles:** source applications remain authoritative; Rosalind stores synchronised canonical representations and derived retrieval data; every resource retains provenance; processing is asynchronous, idempotent, versioned and resumable; deletion propagates to all derived data; each user's persistent data remains independently isolated.

Elasticsearch is not part of the initial implementation. The decision is to start with PostgreSQL full-text search and pgvector, then benchmark against real workloads before introducing a dedicated search system.

## 2. Architectural principles

1. **Source of truth:** Stalwart remains authoritative for mailbox and email state. Rosalind is a synchronised representation for integration and retrieval, not a replacement mail server.
2. **Per-user data isolation:** each user has an independent Rosalind data environment, including canonical data, extracted content, chunks, embeddings, object references, synchronisation state and backups.
3. **Separation of planes:** the control plane manages users/environments; the personal data plane owns persistent user data; the compute plane runs connectors, processing, indexing and retrieval.
4. **Portable processing:** connectors and processing stages use internal contracts. Core application logic should not depend directly on Stalwart, Temporal, SQLAlchemy sessions, pgvector or a particular embedding runtime.
5. **Derived data is rebuildable:** chunks, embeddings and search representations are versioned outputs. They must be reproducible from persisted canonical/extracted content and versioned processing configuration.
6. **Provenance:** every canonical resource and derived representation must trace back to its source resource, source revision/content hash and processing versions.
7. **Privacy by design:** source credentials are read-only where possible; user content is not placed in workflow histories or ordinary logs; deletion, retention, access control and backup policies apply to all derived content too.

## 3. Service boundaries and deployment model

### 3.1 Logical components

Use the following responsibility boundaries:

| Component | Responsibility | Does not own |
|---|---|---|
| **Source Integration** | Source-specific clients, initial and incremental sync, source state, mailbox membership changes, source deletion detection | Canonical content-processing rules, retrieval logic |
| **Content Processing** | MIME parsing, body and attachment extraction, content normalisation, extraction status and versioning | Source synchronisation or vector search |
| **Indexing** | Chunking, embedding generation, vector persistence, lexical indexing and reindexing | Source-system state or canonical resource identity |
| **Retrieval / Application API** | Structured queries, lexical/vector/hybrid retrieval, access checks, evidence/context assembly and later RAG | Source ingestion and background processing |
| **Control Plane** | User and environment registration, configuration, deployment lifecycle and service discovery | Unrestricted access to personal content |
| **Workflow Orchestration** | Durable coordination, retries, signals, cancellation, schedules and workflow history | Canonical personal data or source content |

These are logical boundaries, not a requirement for a separate microservice for every row. In the first implementation, use one Python codebase and a small number of deployable applications/worker pools.

### 3.2 Initial deployable processes

| Deployment | Work performed | Scale according to |
|---|---|---|
| API process | Application and retrieval endpoints | Query concurrency and latency |
| Connector worker pool | JMAP sync, reconciliation and source change handling | Number of accounts, source latency and sync backlog |
| Processing worker pool | MIME, HTML and attachment extraction | CPU, memory and parser throughput |
| Embedding/indexing worker pool | Chunk creation, embedding inference and vector persistence | Token throughput, CPU/GPU capacity and indexing backlog |
| Temporal workers | Execute workflow activities on their task queues | Workload-specific task queue demand |
| Control plane | Environment registration and lifecycle management | User/environment count |

The worker pools can use the same container image with different entry points and task queues. Embedding inference should be independently scalable because its resource profile may differ substantially from MIME parsing and database operations.

Do **not** create separate services for HTML cleanup, MIME parsing, chunking, each embedding model or each file format in the initial version.

### 3.3 Repository structure

A suggested modular-monolith layout:

```text
rosalind/
├── apps/
│   ├── api/
│   ├── connector_worker/
│   ├── processing_worker/
│   ├── indexing_worker/
│   └── temporal_worker/
├── modules/
│   ├── identity/
│   ├── sources/
│   │   ├── domain/
│   │   ├── application/
│   │   ├── infrastructure/
│   │   └── connectors/email/stalwart/
│   ├── resources/
│   │   ├── domain/
│   │   ├── application/
│   │   └── infrastructure/
│   ├── extraction/
│   │   ├── domain/
│   │   ├── application/
│   │   └── adapters/
│   ├── indexing/
│   │   ├── chunking/
│   │   ├── embeddings/
│   │   ├── vector_stores/
│   │   └── lexical_search/
│   ├── retrieval/
│   │   ├── application/
│   │   ├── authorization/
│   │   └── adapters/
│   └── orchestration/
│       ├── workflows/
│       ├── activities/
│       └── schedules/
├── shared/
│   ├── contracts/
│   ├── events/
│   ├── observability/
│   └── configuration/
├── migrations/
└── tests/
    ├── unit/
    ├── integration/
    ├── lifecycle/
    └── retrieval/
```

Keep domain and application modules independent from infrastructure-specific imports. Use ports/adapters for source connectors, persistence, object storage, embedding providers and vector stores.

Example interfaces:

```python
class EmbeddingProvider(Protocol):
    async def embed_documents(
        self, texts: Sequence[str]
    ) -> Sequence[Sequence[float]]: ...

    async def embed_query(self, text: str) -> Sequence[float]: ...


class VectorStore(Protocol):
    async def upsert(self, documents: Sequence[IndexedChunk]) -> None: ...

    async def delete_by_resource(self, resource_id: UUID) -> None: ...

    async def search(self, query: VectorQuery) -> Sequence[SearchResult]: ...
```

A PostgreSQL/pgvector implementation is the initial adapter. The interfaces should not force a second vector database to be operated now.

## 4. Data ownership and persistence

### 4.1 Per-user environment

Preserve the existing separation between the email service and Rosalind:

```text
User A
├── Email environment (source of truth)
│   ├── Stalwart PostgreSQL database
│   └── Stalwart SeaweedFS bucket
│
└── Rosalind personal data environment
    ├── PostgreSQL + pgvector
    └── SeaweedFS / S3-compatible object storage (when required)
```

The connector reads from Stalwart and writes to the corresponding Rosalind environment. Do not add RAG-specific tables to Stalwart's database or depend on its internal database schema.

Do not create a Temporal cluster per user by default. Workflow orchestration can be shared where the deployment and trust model permit it, while user data remains in separately controlled personal data environments. Workflow histories should contain minimal identifiers and operational metadata, not message bodies, attachment contents or embeddings.

### 4.2 PostgreSQL responsibilities

PostgreSQL is the canonical store for Rosalind's synchronised and derived structured data. It should contain:

- Source account records and connector configuration references.
- JMAP synchronisation state/checkpoints.
- Canonical email, thread, mailbox and participant records.
- Attachment metadata and object-storage references.
- Extracted and normalised content.
- Versioned chunks.
- Embedding profile metadata and vectors via pgvector.
- Processing status and minimal job references.
- Tombstones/deletion state.
- Transactional outbox events.

Suggested logical tables (refine during schema design):

| Table | Purpose |
|---|---|
| `sources` / `source_accounts` | Connected source and account identity |
| `sync_states` | JMAP state tokens and reconciliation checkpoints |
| `mailboxes` | Source mailbox metadata |
| `emails` | Canonical email envelope and source identity |
| `email_threads` | Thread identity and metadata |
| `email_participants` | From, To, CC, BCC and Reply-To entries |
| `email_mailboxes` | Many-to-many mailbox membership |
| `attachments` | Attachment metadata and storage references |
| `extracted_contents` | Normalised text and extraction provenance/version |
| `chunking_profiles` | Versioned chunking configuration |
| `chunks` | Text segments, order and source offsets/structure |
| `embedding_profiles` | Model/revision/dimension/distance configuration |
| `embeddings` | Vector and associated chunk/profile identity |
| `processing_records` | Processing state, attempts and errors where needed |
| `deletion_tombstones` | Durable deletion state and generation/version |
| `outbox_events` | Durable events waiting for workflow dispatch |

Use typed relational tables for domain entities. JSONB can hold genuinely variable source-specific metadata, but should not replace relational identity, lifecycle and relationship fields.

### 4.3 Object storage

Stalwart already stores original message data and attachments in its own object storage. Avoid copying all binaries into Rosalind by default.

- Keep Stalwart authoritative for the original email and attachments.
- Retrieve original MIME content through a supported source interface.
- Store extracted text and processing metadata in PostgreSQL.
- Store a binary in Rosalind only when caching, portability, independent availability or a product requirement justifies it.
- Make cache retention and deletion explicit.
- If caching binaries, use content hashes (e.g. SHA-256) for integrity and deduplication, and stable per-user object keys.

Do not rely on Stalwart's private storage layout as a public Rosalind integration contract.

### 4.4 Search and vectors

Initial design:

- PostgreSQL `tsvector` / full-text indexes for lexical retrieval.
- pgvector for dense vectors and approximate nearest-neighbour search.
- Structured relational filters for sender, recipient, mailbox, date, thread, attachment and lifecycle state.
- Application/SQL-layer hybrid retrieval, initially combining lexical and vector candidate lists with Reciprocal Rank Fusion (RRF).

Elasticsearch is excluded from the initial deployment. It can be introduced later as a derived search projection if measurements justify its operational cost and its isolation model is compatible with per-user data environments.

## 5. Synchronisation from Stalwart

### 5.1 Protocol

Use Stalwart's JMAP API for the initial connector. Keep the connector contract generic so that future Gmail, Microsoft Graph, IMAP or other connectors can translate their own semantics into Rosalind's internal source-change model.

### 5.2 Initial sync

1. Discover the source account and its mailboxes.
2. Enumerate emails with pagination and bounded batches.
3. Fetch email metadata and required content/MIME data.
4. Persist canonical email identity and mailbox membership idempotently.
5. Persist the source state/checkpoint only after the corresponding changes have been durably recorded.
6. Enqueue content extraction for new or changed content.
7. Track incomplete work without treating the whole account import as failed.

### 5.3 Incremental sync

Use JMAP state and change APIs to detect created, updated and destroyed emails. Persist state tokens in the user's Rosalind database. Treat push notifications as hints that a source may have changed; the connector should still query authoritative JMAP state. Run periodic reconciliation as a recovery mechanism for missed notifications or operational gaps.

A checkpoint must never advance beyond changes durably written to PostgreSQL and their corresponding outbox events.

### 5.4 Separate content changes from mailbox-state changes

Not every source update requires content extraction or a new embedding.

| Change | Re-extract content? | Update searchable metadata? |
|---|---:|---:|
| New email | Yes | Yes |
| Body or subject changed | Yes | Yes |
| Attachment contents/association changed | Yes, for affected content | Yes |
| Email moved between mailboxes | No | Yes |
| Read/unread or flag changed | No | If that field is indexed/filtered |
| Archive | No | Yes, if mailbox membership is represented |
| Move to Trash | No | Update visibility/lifecycle state |
| Permanent destruction | No | Remove all derived representations |

Keep mailbox membership separate from email identity. Do not use RFC `Message-ID` as the sole primary key: it can be absent or duplicated. Use an internal UUID and a source-scoped unique key based on the provider/account and source object ID. Preserve RFC message identifiers for threading and interoperability.

## 6. Canonical email model and extraction

### 6.1 Canonical resources

Use typed models for at least:

- `Email`
- `EmailThread`
- `Mailbox`
- `EmailParticipant`
- `Attachment` (which can later become or link to a generic `Document` resource)

Every resource should preserve:

- Internal stable UUID.
- Source/provider and source account.
- Source object ID.
- Source revision/state where available.
- Created/updated timestamps where available.
- Content hash.
- Provenance and lifecycle state.

### 6.2 Email metadata

Extract and normalise sender/recipient details, subject, sent/received timestamps, source thread identity, mailbox membership, flags/keywords, MIME type and size, Message-ID, In-Reply-To and References. Preserve original values when normalisation may alter meaning; store normalised values separately where useful.

### 6.3 MIME and body extraction

Use Python's standard `email` package as the initial MIME parser. Handle:

- `text/plain` and `text/html` alternatives.
- Character sets and transfer encodings.
- Multipart messages and nested `message/rfc822`.
- Inline content and Content-ID references.
- Malformed MIME and unsupported sections with explicit extraction status.

Prefer plain text when it is a useful representation; otherwise convert HTML to readable text while preserving paragraphs, headings and links. Preserve the original source content where available. Do not aggressively remove signatures or quoted history in v1. Where feasible, identify quoted sections and signatures separately while retaining the complete normalised body.

### 6.4 Attachments

Treat attachments as separate resources linked to the parent email, not as text blindly appended to the email body. Persist filename, declared and detected MIME type, size, SHA-256, Content-ID, storage reference, extraction status and extracted-text reference.

Initial format support can include:

| Format | Candidate extractor |
|---|---|
| PDF | PyMuPDF |
| DOCX | python-docx |
| XLSX | openpyxl |
| HTML | BeautifulSoup |
| Plain text | Built-in decoding / text handling |
| Images | Defer OCR in the first version |

Unsupported formats should receive an explicit status, not silently disappear. Treat attachments as untrusted input: enforce file-size limits, MIME/content validation, parser timeouts, decompression limits and safe temporary-file handling. Broader format support or a general extraction service can be evaluated later.

## 7. Chunking and embedding

### 7.1 Chunking policy

Chunk individual email messages, not entire threads. Preserve thread relationships so retrieval can obtain surrounding context when useful.

Initial email chunking defaults to test and benchmark:

- Target: approximately 400–500 tokens (the previously discussed 480-token target is a starting point).
- Maximum: approximately 700 tokens.
- Overlap: approximately 50–80 tokens.
- Split at paragraph boundaries first, then sentence boundaries.
- Keep short emails as a single chunk.
- Preserve chunk order and structural/source offsets where practical.
- Keep subject, participants, dates and headers as structured metadata; include selected context in indexed text where it demonstrably helps retrieval.
- Treat attachment text as separate extracted content with document-appropriate chunking.

Do not discard quoted email history in v1. Preserve it and evaluate strategies for reducing duplicate quoted text later.

### 7.2 Embedding provider

Start with BGE-M3 as a candidate, behind an `EmbeddingProvider` interface. It is a multilingual model and is a reasonable candidate for mixed French/English archives, but retrieval quality must be measured on a representative corpus before finalising the choice.

Generate embeddings in batches. Keep inference in its own worker pool so GPU/CPU-intensive inference does not compete directly with source synchronisation or MIME parsing.

### 7.3 Versioned profiles

An embedding profile should identify at least:

- Model name and exact revision.
- Vector dimension.
- Distance/similarity metric.
- Tokenizer revision.
- Normalisation configuration.
- Any embedding-specific preprocessing configuration.

Version chunking separately from embedding profiles. An embedding is a derived artefact of a specific chunk and a specific embedding profile. Use a unique constraint such as `(chunk_id, embedding_profile_id)`.

Never compare vectors from incompatible embedding spaces. Do not overwrite an active model's vectors in place during a model migration.

### 7.4 Model and chunking migration

Use a blue/green process:

1. Create a new chunking or embedding profile.
2. Generate new chunks/embeddings from persisted extracted content.
3. Populate the new active candidate representation.
4. Evaluate retrieval quality and operational performance.
5. Switch the active profile/index configuration.
6. Retain the previous representation for a defined rollback window, then retire it according to retention policy.

This should not require re-fetching messages from Stalwart or re-running MIME extraction when the source content and extraction version have not changed.

## 8. Email lifecycle and deletion

### 8.1 Distinguish mailbox operations

Do not treat every user-facing “delete” action as permanent destruction. The connector must translate source-specific semantics into Rosalind lifecycle events.

| Source operation | Rosalind treatment |
|---|---|
| New email | Create canonical record and enqueue processing |
| Move between mailboxes | Update membership; preserve content and embeddings |
| Read/unread or flag change | Update metadata only |
| Archive | Update membership; keep indexed |
| Move to Trash | Preserve canonical content; exclude from normal search or expose only in Trash search according to product policy |
| Restore from Trash | Restore normal visibility; reuse content/embeddings if still valid |
| Permanent source deletion | Tombstone immediately, then purge derived representations asynchronously |
| Source disconnection | Apply an explicit retain-or-delete policy; do not assume disconnection means deletion |

For JMAP, distinguish mailbox membership/keyword updates from explicit destruction of the email object. Confirm the exact Stalwart behaviour in integration tests.

### 8.2 Tombstones and logical deletion

On permanent deletion:

1. The connector detects the source destruction.
2. In a PostgreSQL transaction, mark the canonical resource as deleted (or create a durable tombstone), increment its generation/revision and insert a deletion event into the outbox.
3. Retrieval immediately excludes the resource. Do not wait for background cleanup.
4. A deletion workflow cancels or invalidates pending processing and removes chunks, embeddings, extracted content, cached binaries and any other derived representation.
5. Mark the deletion workflow complete after the relevant cleanup has been confirmed.
6. Physically purge retained content when cleanup and the configured retention policy permit it; retain only the minimal deletion evidence required for correctness and audit.

Retrieval must verify resource lifecycle/authorization against canonical state. A stale vector or chunk must not be sufficient to return deleted content.

### 8.3 Prevent deletion/indexing races

A worker may finish embedding after a user deletes the source email. Prevent resurrection with a monotonically increasing resource generation or content version.

Every processing/indexing command carries the expected generation and content hash. Before committing output, verify that the resource is still active and the generation/hash still match. Stale work must be discarded. A deletion increments the generation, making earlier work invalid.

Deletion is idempotent: receiving the same deletion event repeatedly must be safe.

### 8.4 Trash and permanent deletion are different states

Use explicit lifecycle fields rather than inferring deletion from a mailbox name or empty mailbox membership. A conceptual status model could include `ACTIVE`, `TRASHED`, `DELETED` and `SOURCE_UNAVAILABLE`, with timestamps/reason and separate mailbox membership. Final status definitions should match the source connector contract and product semantics.

## 9. Workflow orchestration with Temporal

Use **Temporal** as the production workflow orchestrator. It is selected for durable, long-running and failure-prone workflows, including retries, signals, cancellation, resumption and workflow state. A database-backed queue is acceptable for an early MVP, but Temporal is the recommended production direction.

### 9.1 Workflow definitions

| Workflow | Scope | Responsibilities |
|---|---|---|
| `AccountSyncWorkflow` | Long-running per connected source account | Initial sync, incremental sync, JMAP state, notifications/signals, periodic reconciliation and disconnection |
| `ResourceProcessingWorkflow` | Per resource revision or bounded batch | Extraction, normalisation, chunking, embedding and persistence |
| `ResourceDeletionWorkflow` | Per deletion request/resource | Logical deletion follow-up, cancellation/invalidation and derived-data cleanup |
| `ReindexWorkflow` | Per target chunking/embedding profile | Backfill from canonical/extracted content, validation, activation and retirement |

Use bounded batches for initial imports and reindexing. Do not create a workflow for every paragraph or individual token/chunk. Resource-level workflows may be appropriate for normal updates; batch workflows may be more efficient for large backfills.

### 9.2 Activities and task queues

External I/O belongs in Temporal Activities, not deterministic Workflow code. Activities should be idempotent and safe to retry.

Use separate task queues/worker capacities for different workload profiles, for example:

- `source-io`: JMAP and source API operations.
- `content-extraction`: MIME and attachment parsing.
- `embedding`: batched model inference.
- `persistence-indexing`: PostgreSQL writes and index maintenance.

The exact number of queues should follow measured workload needs; avoid unnecessary fragmentation.

### 9.3 Workflow data and security

- Pass resource IDs, source IDs, generations, content hashes and object references through workflows.
- Do not pass message bodies, attachment contents or embedding arrays as workflow arguments.
- Keep workflow histories free of unnecessary personal content because workflow history is persisted by the orchestration service.
- Use Continue-As-New or equivalent lifecycle practices for long-lived account sync workflows so histories remain bounded.
- Keep user content and canonical state in the user's data environment.
- A shared Temporal cluster is acceptable only if it meets the chosen deployment and tenant-isolation model; do not create one cluster per user by default.

### 9.4 Transactional outbox

A PostgreSQL transaction cannot atomically commit both canonical data and a Temporal workflow start. Use an outbox:

1. Commit the canonical change and an `outbox_events` row in the same PostgreSQL transaction.
2. An outbox relay reads undelivered events and starts/signals the appropriate Temporal workflow.
3. Mark the outbox event delivered only after successful handoff.
4. Retry failures; use stable event/workflow identifiers to avoid duplicate effects.

The outbox is the durable bridge between the personal data database and workflow orchestration. Temporal is not the canonical event store or a general-purpose replacement for every messaging system. Kafka is not required initially; consider it only when a clear event-streaming/replay requirement emerges.

## 10. Processing state, idempotency and observability

### 10.1 Separate source sync state from processing state

An email can be synchronised successfully while attachment extraction or embedding fails. Track these states independently.

For example:

```text
Source state:       SYNCED
Extraction state:   COMPLETED
Chunking state:     COMPLETED
Embedding state:    FAILED
Vector persistence: PENDING
```

### 10.2 Idempotency keys

Use deterministic keys derived from input identity and processing configuration. For example:

```text
extraction_key = hash(resource_id, source_content_hash, extractor_version)
chunking_key   = hash(extracted_content_id, chunking_profile_id)
embedding_key  = hash(chunk_id, embedding_profile_id)
```

If a result already exists for the same key, skip the work. If the source content or profile changes, create a new derived representation.

### 10.3 Observability

Capture operational metrics without logging personal message content:

- Sync lag and number of source changes pending.
- Initial sync throughput and completeness.
- Extraction success/failure rate by MIME type.
- Attachment extraction success and unsupported-format counts.
- Chunking and embedding throughput.
- Indexing backlog and end-to-end time from source change to search availability.
- Retry counts and activity/workflow failures.
- Duplicate/idempotency conflict counts.
- Deletion propagation latency and incomplete deletions.
- Database size, vector-index size, query latency and resource consumption.

Use structured logs with environment/account identifiers that are safe for operations, resource IDs where permitted, workflow/activity IDs and error categories. Avoid email subjects, addresses and message bodies in ordinary logs.

## 11. Retrieval and search

The initial retrieval system should combine:

1. **Structured retrieval:** exact metadata, dates, sender/recipient, mailbox, thread and attachment filters.
2. **Lexical retrieval:** PostgreSQL full-text search.
3. **Semantic retrieval:** pgvector similarity search.
4. **Hybrid ranking:** combine candidate rankings, initially with RRF in SQL or the application layer.

Do not route every question to vector search. Exact identifier/name/phrase queries and structured questions should use structured or lexical retrieval as appropriate.

Use approximate vector indexes (evaluate HNSW and IVFFlat) only after measuring the corpus and workload. Pay particular attention to filtered approximate search: filters can reduce the number of matching candidates returned. Test filtered recall and latency with realistic user/mailbox/date constraints, and evaluate iterative scans, partial indexes or partitioning if needed.

The canonical lifecycle state must be applied at query time so stale derived records cannot expose deleted, trashed or unauthorized resources.

## 12. Scaling considerations

### 12.1 Scale worker pools independently

- Connector capacity follows connected-account count, JMAP latency and sync lag.
- Extraction capacity follows CPU, memory and attachment mix.
- Embedding capacity follows token throughput and available CPU/GPU inference resources.
- API capacity follows query concurrency and p95/p99 latency.

Batch embedding requests. Bound batch sizes by model token limits and memory. Keep inference separate from database transactions.

### 12.2 PostgreSQL and pgvector

pgvector is the initial vector store because it keeps canonical metadata, chunks and vectors in the user's independent PostgreSQL environment and reduces duplicated infrastructure. It also permits transactional persistence of chunks and embeddings with related canonical state.

It is not a guarantee that one PostgreSQL database will meet every future scale target. Benchmark:

- Number of chunks/vectors per user.
- Vector dimensions and storage footprint.
- HNSW/IVFFlat build time and query latency.
- Filtered-search recall.
- Concurrent query and ingestion workloads.
- Index maintenance and vacuum behaviour.
- Per-user database count, connection pressure and backup/restore operations.

A 1,024-dimensional float32 vector occupies about 4 KB before database/index overhead. One million such vectors therefore need roughly 4.1 GB of raw vector values alone. Actual storage will be higher due to row, index, metadata and backup overhead.

Do not introduce a separate Elasticsearch cluster or a second canonical vector store solely as a precaution. Add a dedicated search system only when benchmarks show a material need and the isolation/operating model has been designed.

### 12.3 Per-user database operations

The per-user database decision has operational implications as the user count grows: provisioning, migrations, connection pooling, backups, restore, monitoring, upgrades and lifecycle management must be automated. The control plane should register and locate environments without becoming a central content database.

## 13. Testing and evaluation

### 13.1 Synchronisation and lifecycle tests

Test at minimum:

- Initial sync with pagination and large mailbox counts.
- Incremental sync from saved JMAP state.
- Repeated processing of the same change (idempotency).
- New email, content update, mailbox move, archive, Trash, restore and permanent destruction.
- Missed push notification followed by reconciliation.
- Worker failure before and after database commit.
- Outbox relay unavailable and subsequent recovery.
- Concurrent update and deletion.
- Old embedding/index activity completing after deletion (must not resurrect data).
- Source disconnection with both retain and delete policies.

### 13.2 Extraction corpus

Build representative fixtures containing:

- Short and long emails.
- French and English content.
- Plain text, HTML and multipart alternatives.
- Quoted replies and signatures.
- Inline images and nested messages.
- Malformed or unusual MIME.
- Multiple attachments and supported/unsupported formats.

Measure extraction completeness and keep source fixtures so parser changes can be regression-tested.

### 13.3 Retrieval evaluation

Create a small judged query set with expected relevant emails/attachments. Measure:

- Recall@10.
- Precision@10.
- MRR@10.
- nDCG@10.
- Evidence@10, using the project's defined evidence-relevance criteria.
- Filtered-search recall and latency.

Keep ingestion quality separate from retrieval quality: a retrieval engine cannot recover content that was never synchronised or correctly extracted.

## 14. Delivery plan

### Phase 1 — Canonical model and synchronisation

- Define source/resource identity and provenance contracts.
- Define email, thread, mailbox, participant and attachment schemas.
- Implement the Stalwart JMAP connector.
- Implement initial and incremental sync, checkpoint persistence and reconciliation.
- Separate content revisions from mailbox-state changes.
- Add source lifecycle tests.

**Exit condition:** a mailbox can be fully imported and kept synchronised without duplicates, with reliable update and deletion detection.

### Phase 2 — Content extraction

- Retrieve raw MIME through supported Stalwart interfaces.
- Implement MIME parsing and plain-text/HTML extraction.
- Implement attachment metadata and initial PDF/DOCX/XLSX/text extraction.
- Persist extracted content and version metadata.
- Add parser limits, failure statuses and regression fixtures.

**Exit condition:** canonical emails and supported attachment content are available in PostgreSQL with provenance and repeatable extraction.

### Phase 3 — Orchestration and lifecycle reliability

- Deploy Temporal and Python workers.
- Implement account sync, resource processing and deletion workflows.
- Add transactional outbox and relay.
- Implement tombstones, generation fencing and async purge.
- Add retries, cancellation and failure-recovery tests.

**Exit condition:** processing and deletion remain correct through worker, database and orchestration failures.

### Phase 4 — Chunking, embeddings and retrieval index

- Implement versioned chunking.
- Integrate BGE-M3 behind `EmbeddingProvider`.
- Add embedding profiles and pgvector persistence.
- Add PostgreSQL full-text indexing.
- Implement hybrid candidate retrieval and source/lifecycle filtering.
- Add versioned reindex workflow and profile activation/rollback.

**Exit condition:** email and supported attachment chunks are searchable through lexical, vector and hybrid retrieval, with measurable retrieval quality.

### Phase 5 — Production hardening and scaling

- Automate per-user environment provisioning, migrations and backups.
- Add metrics, structured logs and alerts.
- Load-test sync, parsing, embedding and retrieval independently.
- Test backup/restore and complete deletion propagation.
- Review credential storage, authorization, network boundaries and workflow-history data minimisation.
- Define retention and source-disconnection policies.

**Exit condition:** the system can operate predictably under measured workload and recover from documented failures.

## 15. Explicit non-goals for this milestone

Do not include these unless a concrete requirement emerges:

- A microservice for every extraction or transformation stage.
- Kafka or a general-purpose event streaming platform.
- Elasticsearch as a second search engine from day one.
- A second independent vector database.
- LLM answer generation and full RAG query orchestration (the ingestion milestone should provide searchable evidence first).
- Reranking before a retrieval baseline exists.
- Advanced semantic deduplication.
- Cross-source person/entity resolution.
- OCR, image embeddings and multimodal retrieval.
- Full agent-scoped privacy policy engine and cumulative disclosure analysis.
- Kubernetes or a distributed deployment topology before operational requirements justify it.

Basic authorization, read-only source access, provenance, source deletion propagation, protected credentials, content-safe logging and per-user isolation are not deferred.

## 16. Open decisions to validate during implementation

These points were not fully specified and should remain explicit decisions rather than hidden assumptions:

1. **Trash semantics:** exact Stalwart/JMAP mailbox and deletion behaviour, and whether Trash is excluded from normal search or searchable through a separate scope.
2. **Source disconnection:** whether disconnecting an account retains the synchronised copy or triggers deletion; this should be a user-visible policy.
3. **Binary caching:** whether Rosalind caches raw MIME/attachments for portability or retrieves them from Stalwart when needed; define retention and purge rules.
4. **Embedding runtime and model revision:** BGE-M3 is the initial candidate, but model revision, runtime, batch sizing and deployment location require benchmarking.
5. **Chunking configuration:** 480-token target and 50–80-token overlap are starting hypotheses, not final quality claims.
6. **PostgreSQL operations at scale:** database-per-user provisioning, connection pooling, migration rollout, backups and restoration need a concrete operational design.
7. **Temporal deployment:** select Temporal Cloud or self-hosted Temporal according to data-residency, operator-access, availability and deployment requirements.
8. **Retention and deletion evidence:** define how long tombstones and minimal deletion audit evidence are retained after content is purged.
9. **Multilingual lexical search:** select and test PostgreSQL text-search configurations for French and English email corpora.
10. **Search migration threshold:** define benchmark-based criteria that would justify adding Elasticsearch or another specialised search system.

---

## 17. Final target state for this milestone

The milestone is complete when each user's email account is continuously synchronised from Stalwart into that user's independent Rosalind environment; emails and supported attachments are represented as canonical, provenance-preserving resources; content is extracted and normalised; chunks and embeddings are versioned and stored in PostgreSQL/pgvector; lexical and semantic search are available; and source updates, Trash, restoration and permanent deletion propagate reliably through the entire derived-data lifecycle.

The result should be a reusable resource-processing foundation. Future connectors for calendars, contacts, notes and documents should reuse the synchronisation contracts, workflow orchestration, persistence conventions, provenance, extraction lifecycle, versioning and indexing infrastructure while retaining source-specific connectors and extraction logic.
