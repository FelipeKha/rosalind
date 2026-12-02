# Rosalind — Indexing Service Implementation Specification

- **Document type:** Implementation specification
- **Status:** In progress — v1 vertical slice implemented in `indexing/`
- **Scope:** Email and email-attachment indexing, with reusable contracts for future resource types
- **Predecessors:** Source Integration Service; Content Processing Service
- **Next milestone:** Retrieval API and retrieval evaluation

---

## Implementation notes (as built)

The v1 service lives in `indexing/` (package `rosalind_indexing`) and follows the
same service conventions as `content-processing/`.

- **Trigger contract:** consumes the existing `content.ready` event. Its real
  payload fields are `source_generation`, `content_kind`, `attachment_id`,
  `extracted_content_id`, `extracted_content_hash`, `profile_version`; envelope
  routing fields are `environment_id`, `source_account_id`, `resource_id`.
  The conceptual `content_id`/`content_generation` names in §4 map to these.
- **Workflow:** `IndexContentWorkflow` on the `indexing` Temporal task queue
  (matching `ROSALIND_CP_INDEXING_TASK_QUEUE`). Deletion is
  `DeleteIndexedResourceWorkflow`, triggered by `content.resource.deleted`.
- **Persistence:** normalized `indexing` schema — `chunking_profiles`,
  `embedding_profiles`, `chunks`, `embeddings`, `resource_index_state`,
  `indexing_runs`, `active_profiles`, `outbox_events`. No cross-schema foreign
  keys; no writes outside `indexing`.
- **Chunk metadata:** read from `source.emails` and `content.extracted_contents`
  / `content.attachments` through narrow column contracts in
  `rosalind_contracts.schema`. The pure chunker/prefix/tokenizer are adapted
  from the backend prototype.
- **Embeddings:** BGE-M3 dense, unit-normalized, stored as `halfvec(1024)`;
  provider behind `Embedder` (in-process FlagEmbedding by default, TEI
  optional). Profile identity is immutable; dimensions validated before write.
- **Lexical representation:** ParadeDB BM25 index on `indexing.chunks`
  (`indexing_chunks_bm25`), not `tsvector`. The compose Postgres is ParadeDB.
- **Idempotency/fencing:** deterministic chunk ids, unique
  `(content_id, chunking_profile_id, seq)`, unique run key, and
  source/content generation checks before every commit. Duplicate events return
  `already_indexed`; stale generations are ignored.

Operationally, the migrator catalog must bundle `indexing/migrations` as the
`indexing` component (depending on `content`), and environment provisioning
must enable the `vector` and `pg_search` extensions before migrations run.

Reindexing and activation are available as `ReindexWorkflow`,
`ActivateProfilesWorkflow`, and `ReconcileIndexingWorkflow`, started through
`python -m rosalind_indexing.admin` (or `just indexing-reindex`,
`indexing-activate`, `indexing-reconcile`). A backfill builds chunks and
embeddings under the configured profiles without changing the active profile;
activation is an explicit, separate step.

Remaining integration work: the retrieval evaluation corpus/baseline and
production hardening (metrics dashboards, load tests, backup/restore drills).

---

## 1. Objective

Build an independently deployable Indexing Service that transforms versioned, normalised content produced by the Content Processing Service into retrieval-ready representations.

The service is responsible for:

1. Creating versioned chunks from extracted content.
2. Generating dense embeddings through a replaceable embedding-provider interface.
3. Persisting chunks and vectors in the user's PostgreSQL database using pgvector.
4. Maintaining PostgreSQL full-text search representations.
5. Handling updates, deletion, reprocessing and embedding-model migrations.
6. Exposing stable indexing contracts for future resource types such as notes and documents.

The Indexing Service does **not** implement query-time retrieval, RAG, LLM orchestration or source synchronisation.

### 1.1 Expected outcome

For each active email or supported attachment content version, Rosalind has:

- One or more versioned chunks.
- Chunk provenance and location within the original content.
- An embedding for each chunk under the selected embedding profile.
- A lexical-search representation.
- A recorded indexing status and processing history.

All persistent outputs belong to the corresponding user's independent Rosalind data environment.

---

## 2. Architectural decisions

| Concern | Decision for v1 |
|---|---|
| Service architecture | Python module in the shared codebase, deployed as independent indexing workers |
| Orchestration | Temporal workflows and activities |
| Canonical persistence | PostgreSQL, one database per user |
| Vector persistence | pgvector in the same user database |
| Lexical search | PostgreSQL full-text search (`tsvector`) |
| Embedding model | BGE-M3 initially, behind an `EmbeddingProvider` interface |
| Vector representation | Dense vectors for v1; BGE-M3 sparse/multi-vector capabilities are not in scope initially |
| Similarity metric | Cosine similarity initially; validate against the selected model's recommended configuration |
| Approximate vector index | HNSW initially, subject to benchmark results |
| Chunking | Versioned, resource-specific strategies; email strategy first |
| Search engine | No Elasticsearch in the initial architecture |
| RAG framework | No Haystack dependency in the core indexing implementation |
| Binary storage | SeaweedFS remains responsible for binary objects; indexing stores references, not attachment binaries |

### 2.1 Architectural principles

- PostgreSQL remains the durable store for canonical indexing outputs. Search representations must be rebuildable from persisted extracted content and versioned indexing configuration.
- The Indexing Service consumes Content Processing outputs; it does not fetch messages from Stalwart or parse MIME.
- Chunking and embedding are separate transformations with independently versioned configuration.
- Vectors from different embedding spaces must never be compared as if they were compatible.
- Every indexed representation retains provenance back to its source resource and content version.
- All writes are idempotent and guarded against stale resource generations.
- Cross-service references use stable resource IDs and application-level validation. Do not add foreign keys from indexing tables into source or content service tables.
- Internal foreign keys within the indexing-owned schema are permitted.
- Personal content and embeddings must not be placed in Temporal workflow arguments or logs.

---

## 3. Position in the Rosalind architecture

```mermaid
flowchart TD
    ST[Stalwart] --> SI[Source Integration Service]
    SI --> RAW[(Raw MIME in SeaweedFS)]
    SI --> CP[Content Processing Service]
    RAW --> CP
    CP --> CAN[(Canonical and extracted content in PostgreSQL)]
    CP -->|content.ready event| OUT[Transactional outbox / event relay]
    OUT --> TW[Temporal]
    TW --> IDX[Indexing workers]
    IDX --> CH[Versioned chunking]
    CH --> EMB[Embedding provider]
    CH --> LEX[Lexical representation]
    EMB --> PG[(PostgreSQL + pgvector)]
    LEX --> PG
    PG --> RET[Future Retrieval API]
```

The diagram is logical. In the initial local deployment, Temporal, workers and the user's PostgreSQL database may run on the same machine. Their ownership and interfaces should nevertheless remain separate.

### 3.1 Service responsibilities

| Component | Owns |
|---|---|
| Source Integration | Source account connection, source IDs, mailbox state, source revisions, raw message capture, source deletion detection |
| Content Processing | MIME parsing, attachment extraction, normalised content, extraction versions and content provenance |
| Indexing | Chunk profiles, chunks, embedding profiles, embeddings, lexical representations, indexing runs and active index profiles |
| Retrieval API (future) | Query planning, hybrid candidate retrieval, metadata filters, result aggregation, reranking and access checks |
| Control plane | User/environment registry, deployment configuration and fleet lifecycle |

---

## 4. Input and output contracts

## 4.1 Input: `content.ready`

The Indexing Service starts work only after the Content Processing Service has durably persisted the relevant extracted content.

The event should be emitted through the Content Processing Service's transactional outbox. A proposed event contract is:

```json
{
  "event_id": "uuid",
  "event_type": "content.ready",
  "event_version": 1,
  "environment_id": "uuid",
  "resource_id": "uuid",
  "content_id": "uuid",
  "resource_type": "email",
  "content_generation": 3,
  "source_revision": "opaque-source-revision",
  "content_hash": "sha256",
  "content_type": "text/plain",
  "created_at": "2026-12-02T12:00:00Z"
}
```

This is a proposed contract, not a claim that the Content Processing Service already emits these exact fields. Agree the final schema with that service before implementation.

The event must contain identifiers and version information, not the extracted text itself. The worker resolves the content through an authenticated application-level interface or a database repository scoped to the user's environment.

Required semantics:

- `resource_id` is stable across updates to the same source resource.
- `content_id` identifies one persisted extracted-content representation.
- `content_generation` is monotonically increasing for a resource, including deletion/supersession transitions.
- `content_hash` identifies the exact normalised content input.
- `event_id` supports deduplication.
- The event is delivered at least once; consumers must be idempotent.

## 4.2 Input content interface

The Content Processing Service should expose a stable read contract equivalent to:

```python
@dataclass(frozen=True)
class IndexableContent:
    content_id: UUID
    resource_id: UUID
    resource_type: str
    content_generation: int
    content_hash: str
    content_type: str
    text: str
    language: str | None
    provenance: dict[str, object]
```

For attachments and other documents, `provenance` should additionally carry available structure such as filename, page numbers, headings, worksheet names or section identifiers. Prefer typed fields as resource support matures; do not make arbitrary JSON the only contract.

The Indexing Service must not assume that every resource is an email. Email-specific chunking is one strategy implementing a generic content-indexing interface.

## 4.3 Output: `indexing.completed`

After the selected chunks, embeddings and lexical representations have been durably persisted, emit an event such as:

```json
{
  "event_id": "uuid",
  "event_type": "indexing.completed",
  "event_version": 1,
  "environment_id": "uuid",
  "resource_id": "uuid",
  "content_id": "uuid",
  "content_generation": 3,
  "chunking_profile_id": "uuid",
  "embedding_profile_id": "uuid",
  "chunk_count": 4,
  "created_at": "2026-12-02T12:01:00Z"
}
```

Events should be emitted through an indexing-owned outbox in the same transaction that marks the indexing run complete.

---

## 5. Code organisation

Keep a shared Python codebase and deploy the indexing worker independently. Do not create a network microservice for each stage such as chunking, embedding or lexical indexing.

Suggested structure:

```text
rosalind/
├── apps/
│   └── indexing_worker/
│       ├── main.py
│       └── configuration.py
│
├── modules/
│   └── indexing/
│       ├── domain/
│       │   ├── chunk.py
│       │   ├── chunking_profile.py
│       │   ├── embedding.py
│       │   ├── embedding_profile.py
│       │   ├── indexing_run.py
│       │   └── resource_index_state.py
│       │
│       ├── application/
│       │   ├── index_content.py
│       │   ├── chunk_content.py
│       │   ├── generate_embeddings.py
│       │   ├── update_lexical_index.py
│       │   ├── delete_indexed_resource.py
│       │   └── reindex_content.py
│       │
│       ├── chunking/
│       │   ├── protocols.py
│       │   ├── email.py
│       │   └── document.py
│       │
│       ├── embeddings/
│       │   ├── protocols.py
│       │   ├── bge_m3.py
│       │   └── batching.py
│       │
│       ├── persistence/
│       │   ├── repositories.py
│       │   └── unit_of_work.py
│       │
│       ├── vector_store/
│       │   ├── protocols.py
│       │   └── pgvector.py
│       │
│       ├── search/
│       │   └── postgres_full_text.py
│       │
│       └── orchestration/
│           ├── workflows.py
│           └── activities.py
│
├── migrations/
│   └── indexing/
│       ├── env.py
│       └── versions/
│
└── tests/
    ├── unit/indexing/
    ├── integration/indexing/
    └── evaluation/retrieval/
```

### 5.1 Dependency rules

- Domain code must not import SQLAlchemy, pgvector, Temporal, model runtimes or provider SDKs.
- Application use cases depend on protocols for content access, chunk persistence, embedding providers, vector persistence and event publication.
- Infrastructure adapters implement those protocols.
- Temporal workflows coordinate activities; they do not contain database queries or model inference.
- The Indexing Service must not modify tables owned by Source Integration or Content Processing.

---

## 6. Chunking design

Chunking is a versioned transformation from extracted content to retrieval units. A chunk is not a new source resource and must retain its parent resource and content version.

## 6.1 Initial email chunking strategy

Starting parameters for evaluation:

| Parameter | Initial value |
|---|---:|
| Target chunk size | 480 tokens |
| Maximum chunk size | 700 tokens |
| Overlap | 50–80 tokens |
| Preferred boundaries | Paragraphs, then sentences |
| Short content | Keep as one chunk; do not split artificially |
| Token counting | Use the tokenizer associated with the selected embedding profile |

These are initial experimental defaults, not universal optimal values. Tune them using a representative email corpus and retrieval evaluation.

### 6.2 Email-specific rules

- Treat an individual email as the primary indexable resource.
- Do not concatenate an entire thread into one document.
- Preserve thread ID, subject, sender, recipients and timestamps as structured metadata.
- Keep quoted history and signatures in canonical extracted content. For v1, do not destructively remove them during indexing.
- If the Content Processing Service identifies quoted sections or signatures, preserve those annotations so later chunking profiles can include, exclude or down-rank them without losing source content.
- Include useful contextual metadata (for example, subject) in the chunk representation when appropriate, but keep the original body and metadata separately available.
- Keep chunk sequence and source offsets or section references so results can be traced to the original content.

### 6.3 Attachment and document chunking

Use resource-specific strategies behind a common interface:

| Resource type | Initial strategy |
|---|---|
| PDF | Preserve page boundaries and headings where extraction provides them; split long sections into bounded chunks |
| DOCX | Preserve headings, paragraphs and list boundaries |
| XLSX | Preserve worksheet and table context; do not flatten unrelated cells into one text stream |
| Plain text | Paragraph and sentence boundaries |
| HTML-derived text | Preserve extracted section and heading structure |

OCR, image captioning, visual embeddings and advanced table reconstruction are out of scope for this milestone.

### 6.4 Chunking profile

Every chunk must identify the profile that generated it. The profile should capture at least:

- Strategy name and version.
- Target and maximum token counts.
- Overlap.
- Tokenizer name and revision.
- Boundary and metadata-inclusion rules.
- Preprocessing contract/version.

A change to these parameters creates a new profile. Do not silently mutate an existing profile after it has generated persisted chunks.

### 6.5 Chunk identity and idempotency

Use a deterministic identity or unique constraint based on the content version, chunking profile and chunk sequence/content hash. A proposed uniqueness rule is:

`(content_id, chunking_profile_id, sequence_number)`

Persist a chunk content hash as well. Re-running the same profile against the same content must produce the same logical chunks and must not create duplicates.

---

## 7. Embedding design

## 7.1 Provider abstraction

BGE-M3 is the initial model choice, but the indexing application must not depend directly on its runtime or SDK.

Proposed interface:

```python
class EmbeddingProvider(Protocol):
    async def embed_documents(
        self,
        texts: Sequence[str],
    ) -> Sequence[Sequence[float]]: ...

    async def embed_query(
        self,
        text: str,
    ) -> Sequence[float]: ...
```

The query method is included for the future Retrieval API. The indexing milestone primarily implements document embeddings.

The provider adapter is responsible for:

- Loading or calling the selected model runtime.
- Tokenisation and model-specific input preparation.
- Batched inference.
- Output dimension validation.
- Any configured vector normalisation.
- Converting provider errors into typed application errors.

Do not assume that a model server's default pooling, truncation or normalisation configuration is correct. Pin and test the selected BGE-M3 implementation and record its exact model revision and inference configuration.

## 7.2 Initial embedding configuration

For v1:

- Use BGE-M3 dense embeddings.
- Expect the standard dense output dimension to be 1,024, but validate this from the selected model/runtime and fail fast if it differs.
- Start with cosine similarity.
- Use float32 storage initially unless benchmarks justify half precision.
- Do not implement BGE-M3 sparse or multi-vector retrieval in the first milestone.
- Keep model inference behind an interface so it can run locally or in a separate private model-serving deployment.

The model name alone is not a sufficient version identifier. Record the immutable model revision or artifact digest, tokenizer revision and relevant inference settings.

## 7.3 Embedding profile

An embedding profile should identify an immutable configuration:

- Model name and immutable revision.
- Tokenizer name and revision.
- Dense output dimension.
- Similarity metric.
- Normalisation configuration.
- Runtime/provider identifier and relevant inference options.
- Profile creation time and status.

A unique constraint should prevent duplicate embeddings for the same chunk and profile.

## 7.4 Batch generation

Do not generate vectors one chunk at a time by default.

The embedding worker should:

1. Load pending chunks for one content/profile generation.
2. Group them into batches subject to token and memory limits.
3. Run inference with bounded concurrency.
4. Validate vector count, dimensions and finite numeric values.
5. Persist vectors in batches.
6. Mark each batch complete only after durable persistence.

Keep model inference separate from canonical content persistence. Model-server failures must not affect source synchronisation or extracted content.

## 7.5 Model migrations

Never overwrite vectors from one embedding profile with vectors from an incompatible profile.

For model changes:

1. Create a new immutable embedding profile.
2. Generate new vectors alongside the existing profile.
3. Build and validate the corresponding vector index.
4. Evaluate retrieval quality and latency.
5. Mark the new profile active for retrieval.
6. Retain the old profile for a defined rollback window.
7. Retire old vectors only after the new profile is accepted and retention requirements allow it.

This is a blue-green indexing strategy.

### 7.6 Vector dimensions and physical schema

The initial implementation may use a fixed `vector(1024)` column because the first selected dense model is expected to produce 1,024 dimensions. However, the profile model must record dimensions explicitly.

Do not design the application contract around 1,024 dimensions forever. Before supporting a model with a different output dimension, choose and benchmark a storage strategy: a separate dimension-specific vector table/index, or an unbounded `vector` column with dimension-specific expression/partial indexes. Do not mix incompatible dimensions in one approximate index.

---

## 8. Persistence model

All indexing-owned tables live in the `indexing` PostgreSQL schema of the user's Rosalind database. The indexing Alembic environment owns this schema and its independent Alembic version table.

No foreign keys should cross into `source` or `content` schemas. Store stable IDs and validate references through application-level contracts and reconciliation.

### 8.1 Proposed tables

| Table | Purpose |
|---|---|
| `chunking_profiles` | Immutable chunking configuration and version |
| `embedding_profiles` | Immutable model and vector configuration |
| `chunks` | Chunk text, provenance, sequence, hashes and profile reference |
| `embeddings` | Vector values and chunk/profile identity |
| `resource_index_state` | Current indexed generation and logical availability per resource |
| `indexing_runs` | Per-resource/profile execution status and diagnostics |
| `indexing_outbox` | Durable events emitted after indexing state changes |

### 8.2 Suggested logical schema

```text
chunking_profiles
  id UUID PK
  name
  version
  configuration JSONB
  configuration_hash
  created_at

embedding_profiles
  id UUID PK
  model_name
  model_revision
  tokenizer_revision
  dimensions
  distance_metric
  normalization
  configuration JSONB
  status
  created_at

chunks
  id UUID PK
  resource_id UUID
  content_id UUID
  content_generation BIGINT
  resource_type
  chunking_profile_id UUID FK -> indexing.chunking_profiles
  sequence_number INTEGER
  text TEXT
  content_hash
  token_count INTEGER
  language
  provenance JSONB
  lexical_vector TSVECTOR
  created_at

embeddings
  id UUID PK
  chunk_id UUID FK -> indexing.chunks
  embedding_profile_id UUID FK -> indexing.embedding_profiles
  vector VECTOR(1024) -- initial implementation; see dimension strategy
  content_hash
  created_at

resource_index_state
  resource_id UUID PK
  current_generation BIGINT
  current_content_id UUID
  availability_status
  updated_at

indexing_runs
  id UUID PK
  resource_id UUID
  content_id UUID
  content_generation BIGINT
  chunking_profile_id UUID
  embedding_profile_id UUID
  status
  attempt_count
  error_code
  error_message
  started_at
  completed_at
```

The schema is conceptual. Final SQLAlchemy models and constraints should be defined during implementation.

### 8.3 Important constraints and indexes

At minimum:

- Unique `(content_id, chunking_profile_id, sequence_number)` on chunks.
- Unique `(chunk_id, embedding_profile_id)` on embeddings.
- Index `chunks(resource_id, content_generation)`.
- Index `chunks(content_id, chunking_profile_id)`.
- Index `embeddings(embedding_profile_id, chunk_id)`.
- HNSW index using the chosen pgvector operator class and similarity metric.
- GIN index on the lexical `tsvector` column.
- Indexes supporting `resource_index_state` lookups.

Use PostgreSQL migrations to install the pgvector extension where required. Confirm the extension is available on every supported PostgreSQL deployment before provisioning user environments.

### 8.4 PostgreSQL full-text search

Persist a `tsvector` representation for each chunk so lexical search does not require rebuilding the representation at query time.

The corpus may contain multiple languages. For v1, choose an explicit language configuration and benchmark it against representative French and English data. A language-neutral `simple` configuration is a reasonable baseline for exact-term retrieval, but it does not provide language-specific stemming. Later, use language-aware configurations or separate lexical fields if evaluation demonstrates a benefit.

Do not assume that one English text-search configuration is appropriate for every user's content.

### 8.5 HNSW configuration

Start with an HNSW index for cosine distance if benchmarks confirm it is appropriate for the selected model and workload.

Treat `m`, `ef_construction` and query-time `ef_search` as tunable operational parameters. Do not hardcode a supposedly optimal configuration without measurement.

Filtered vector search needs particular attention: approximate-index filtering can reduce the number of qualifying results. Benchmark realistic filters (resource type, date, mailbox, participant and active profile) and evaluate iterative scans, partial indexes or partitioning where necessary.

---

## 9. Temporal orchestration

Temporal coordinates indexing workflows; it is not the storage system for content, chunks or vectors.

### 9.1 Workflow definitions

**`IndexResourceWorkflow`**

One workflow for a resource content generation and the requested indexing profiles. It coordinates chunking, embedding and lexical persistence.

**`ReindexWorkflow`**

A batch workflow that scans existing extracted content and generates chunks or embeddings for a new profile.

**`DeleteIndexedResourceWorkflow`**

Removes or invalidates chunks, embeddings and indexing state after a resource deletion or content-retention instruction.

### 9.2 Activities

Suggested activities:

- `load_indexable_content`
- `validate_resource_generation`
- `create_chunks`
- `persist_chunks`
- `generate_embedding_batch`
- `persist_embeddings`
- `update_lexical_representations`
- `mark_indexing_complete`
- `delete_resource_index`
- `reconcile_resource_index`

External I/O, database access and model inference belong in activities, not workflow code.

### 9.3 Workflow inputs

Pass only identifiers and configuration references:

```python
@dataclass(frozen=True)
class IndexResourceInput:
    environment_id: UUID
    resource_id: UUID
    content_id: UUID
    content_generation: int
    chunking_profile_id: UUID
    embedding_profile_id: UUID
```

Do not pass email bodies, attachment text, vectors, credentials or large payloads through Temporal history.

### 9.4 Idempotency

Use stable workflow IDs and idempotency keys based on:

- Environment ID.
- Resource ID.
- Content ID or generation.
- Chunking profile ID.
- Embedding profile ID.

Activities must be safe to retry. A retry must not create duplicate chunks, duplicate vectors or stale searchable content.

### 9.5 Worker pools

Separate worker task queues for materially different resource profiles:

- CPU-oriented chunking and lexical indexing.
- Model inference / embedding generation.
- Deletion and reconciliation operations.

Use bounded concurrency and batch sizes. GPU-backed embedding workers should be independently deployable from CPU workers.

---

## 10. Updates, deletion and lifecycle consistency

Indexing is a derived representation of the current content generation. It must never become an independent source of truth.

### 10.1 New content

1. Content Processing commits extracted content and a `content.ready` outbox event.
2. Event relay starts `IndexResourceWorkflow`.
3. Indexing loads the exact content version.
4. It validates that the resource generation is still current and eligible for indexing.
5. It creates versioned chunks.
6. It generates and persists embeddings.
7. It persists lexical representations.
8. It marks the indexing run complete and emits `indexing.completed`.

### 10.2 Updated content

When an email body or attachment content changes:

- Content Processing produces a new content ID/hash and generation.
- Indexing processes the new content version.
- Old chunks and vectors are marked superseded or removed after the new version is committed, according to the selected activation strategy.
- The active resource index state points to the new generation.
- Old representations must not appear in normal retrieval.

Do not delete the previous representation before the replacement is ready unless the old content is no longer authorised or the source has been deleted.

### 10.3 Deletion

The source lifecycle remains authoritative. When an email is permanently deleted:

1. Source Integration records the source deletion/tombstone and emits its durable event.
2. The deletion is propagated to Content Processing and Indexing.
3. Indexing marks the resource unavailable in `resource_index_state` and invalidates the affected generation.
4. Pending or running workflows for older generations are cancelled where possible or prevented from committing by generation checks.
5. Chunks and embeddings are physically deleted according to the retention policy.
6. The deletion workflow verifies completion and records its result.

Trash is not necessarily permanent deletion. A move to Trash should follow the canonical lifecycle policy agreed with Source Integration; it must not be treated as permanent deletion by the Indexing Service.

### 10.4 Prevent stale workers from resurrecting deleted content

Before committing chunks or embeddings, check that:

- The resource is still eligible for indexing.
- The generation matches the current resource generation.
- The content ID/hash still matches the requested work.

Use monotonically increasing generations or revisions. A late activity for generation N must not overwrite or reactivate generation N+1 or a deletion tombstone.

The future Retrieval API must enforce current resource availability. Asynchronous physical index cleanup is not, by itself, an access-control mechanism. Until retrieval is implemented, define and test the resource-state contract that retrieval will use.

### 10.5 Reconciliation

Provide a reconciliation operation that compares current eligible content generations against indexing state. It should identify:

- Missing chunks.
- Missing embeddings for an active profile.
- Superseded generations still marked active.
- Deleted resources with residual indexing records.
- Completed runs with incomplete persisted outputs.

Reconciliation should be resumable and rate-limited.

---

## 11. Reindexing and profile activation

Reindexing is required when chunking, preprocessing or embedding configurations change.

### 11.1 Separate profile versions

- A new chunking strategy creates a new `chunking_profile`.
- A new model or model revision creates a new `embedding_profile`.
- New embeddings must reference the exact chunk and embedding profiles used.
- A model change does not automatically require rechunking if chunk text is unchanged and the new model accepts it.
- A chunking change requires new chunks and embeddings for those chunks.

### 11.2 Blue-green activation

1. Create a new profile.
2. Start a backfill workflow over existing eligible content.
3. Populate new chunks and/or embeddings alongside the active set.
4. Validate completeness and embedding dimensions.
5. Run retrieval evaluation against the new profile.
6. Activate the new profile through an atomic configuration change.
7. Retain the previous profile for rollback.
8. Retire old representations only after the rollback window and retention requirements are satisfied.

The active profile should be explicit in database configuration, not inferred from the newest row or model name.

### 11.3 Reindexing controls

Support:

- Reindex one resource.
- Reindex one source or resource type.
- Reindex all content for a new chunking profile.
- Re-embed existing chunks under a new embedding profile.
- Pause and resume a backfill.
- Report progress and failure counts.

Do not run large backfills inside a single unbounded Temporal workflow history. Use bounded batches and continue-as-new or equivalent workflow patterns.

---

## 12. Security and privacy

Embeddings and chunk text are sensitive derived personal data. Apply the same user isolation and lifecycle requirements as canonical content.

Requirements:

- All writes target the correct user's data environment.
- The worker resolves environment identity through trusted control-plane configuration; do not trust a user-supplied database name or tenant ID without authorization.
- Database credentials are resolved from a secrets manager and never placed in workflow arguments or logs.
- Model requests must follow the configured compute and data-processing trust model. If inference runs remotely, disclose that plaintext chunks are sent to that processing environment.
- Do not log chunk text, email bodies, attachment text, prompts or vectors.
- Use read-only access to Content Processing data where possible; write only to the indexing-owned schema.
- Treat extracted content as untrusted data. It must never be interpreted as instructions by downstream LLM or tool systems.
- Deletion and retention operations must cover chunks and embeddings, not only canonical content.
- Ensure backups and exports include indexing data or can rebuild it according to the documented recovery policy.

---

## 13. Operational reliability and observability

### 13.1 Metrics

Track at least:

| Metric | Purpose |
|---|---|
| `indexing_resources_received_total` | Ingestion volume |
| `indexing_resources_completed_total` | Successful indexing volume |
| `indexing_resources_failed_total` | Failure volume |
| `indexing_processing_duration_seconds` | End-to-end processing latency |
| `chunk_count_per_resource` | Chunking behaviour |
| `embedding_batch_duration_seconds` | Model throughput |
| `embedding_tokens_per_second` | Inference throughput |
| `embedding_failures_total` | Provider reliability |
| `pgvector_write_duration_seconds` | Vector persistence latency |
| `lexical_index_write_duration_seconds` | Full-text indexing latency |
| `indexing_backlog` | Pending work |
| `indexing_reconciliation_mismatches` | Lifecycle correctness |
| `deletion_propagation_duration_seconds` | Deletion performance |

Metrics should be tagged with bounded dimensions such as deployment, worker pool, resource type and profile. Do not use user IDs, resource IDs or content as high-cardinality metric labels.

### 13.2 Logs and tracing

Use structured logs with:

- Workflow ID and activity ID.
- Environment ID in appropriately protected operational contexts.
- Resource ID and content generation where permitted.
- Chunking and embedding profile IDs.
- Error category and retry attempt.

Do not log personal content or credentials. Trace the pipeline across the content-ready event, Temporal workflow and indexing activities.

### 13.3 Failure handling

Classify errors:

- Transient provider or database failures: retry with bounded exponential backoff.
- Invalid content or unsupported resource: record a terminal per-resource status; do not stop account processing.
- Dimension mismatch or invalid model output: fail the profile/activity and alert; do not silently truncate or coerce vectors.
- Missing or deleted content: stop processing and reconcile lifecycle state.
- Schema or configuration incompatibility: fail fast and require deployment correction.

A single malformed email must not block indexing of unrelated resources.

---

## 14. Testing strategy

### 14.1 Unit tests

- Email chunk boundaries and token counts.
- Short email handling.
- Long email splitting and overlap.
- Paragraph and sentence boundary preservation.
- Quoted content and signature preservation.
- Attachment/document chunking boundaries.
- Chunk determinism and content hashes.
- Embedding dimension and finite-value validation.
- Profile compatibility checks.
- Idempotency keys.

### 14.2 Integration tests

Use real PostgreSQL with pgvector enabled, not an in-memory substitute.

Test:

- Migrations and extension installation.
- Chunk and embedding persistence.
- Unique constraints and idempotent upserts.
- HNSW index creation and cosine queries.
- GIN full-text index creation and lexical queries.
- Profile filtering.
- Deletion and generation guards.
- Outbox publication and replay.
- Concurrent indexing attempts for the same content generation.

### 14.3 End-to-end tests

- A `content.ready` event results in persisted chunks, embeddings and lexical representations.
- Duplicate events do not create duplicates.
- A content update supersedes the previous generation.
- Deletion during embedding does not resurrect the resource.
- A model-provider outage is retried without losing content.
- A new embedding profile can be backfilled while the previous profile remains available.
- Reconciliation finds and repairs intentionally introduced inconsistencies.

### 14.4 Retrieval evaluation corpus

Create a small, manually judged email corpus before tuning chunking or embedding parameters. Include short and long emails, multiple languages, HTML-derived content, quoted history, attachments, exact identifiers and conceptual questions.

Evaluate at least:

- Recall@10.
- Precision@10.
- MRR@10.
- nDCG@10.
- Evidence@10, if retained as a project-specific metric.
- Filtered-search recall.

Separate ingestion/extraction correctness from retrieval quality. Poor retrieval can originate from missing or malformed content, chunking, embeddings or search configuration.

---

## 15. Performance and scaling

The Indexing Service must scale independently from source synchronisation and extraction.

### 15.1 Scaling dimensions

- Chunking workers: CPU and database throughput.
- Embedding workers: model-serving capacity, GPU/CPU memory and tokens per second.
- Persistence workers: PostgreSQL write throughput and connection capacity.
- Reindexing workers: bounded batch throughput and acceptable impact on interactive workloads.

### 15.2 Database considerations

- Start with one PostgreSQL database per user, hosted on a manageable number of PostgreSQL clusters where deployment topology permits.
- Use bounded SQLAlchemy connection pools; do not create a permanent pool for every user environment.
- Apply HNSW indexes only after measuring index-build cost, memory and query benefit for the expected data volume.
- Benchmark filtered ANN retrieval, not only unfiltered nearest-neighbour queries.
- Monitor index size, vacuum behaviour, write amplification and autovacuum.
- Keep vector dimensions and embedding profile constraints explicit.
- Consider half-precision storage or quantisation only after measuring retrieval-quality impact.

### 15.3 Backpressure

If embedding inference or PostgreSQL is overloaded:

- Reduce worker concurrency.
- Bound batch sizes.
- Leave work pending in Temporal rather than accumulating unbounded in-memory tasks.
- Prioritise new or updated content over background reindexing where appropriate.
- Rate-limit large profile backfills per PostgreSQL cluster.

---

## 16. Explicitly out of scope

Do not include these capabilities in the initial Indexing Service milestone:

- Retrieval API and query planning.
- RRF implementation at query time.
- Reranking.
- LLM inference and RAG answer generation.
- Haystack integration in the core indexing path.
- Elasticsearch.
- BGE-M3 sparse or multi-vector retrieval.
- OCR, image captioning and visual embeddings.
- Advanced semantic deduplication.
- Cross-source entity resolution.
- Agent-specific governance and disclosure analysis.

The service must preserve the provenance and lifecycle information needed by those future capabilities.

---

## 17. Implementation milestones

### Milestone 1 — Contracts and persistence foundation

- Agree the `content.ready` event and content-access contract with Content Processing.
- Define indexing domain models and repository protocols.
- Create the `indexing` PostgreSQL schema and independent Alembic version table.
- Add pgvector extension provisioning and migration checks.
- Implement chunking and embedding profile tables.
- Define the initial vector dimension and similarity metric.

**Exit criteria:** migrations run against a new user database; contracts and profile records are testable.

### Milestone 2 — Email chunking

- Implement tokenizer-aware email chunking.
- Preserve subject/context metadata and provenance.
- Preserve source offsets or section references where available.
- Add deterministic chunk IDs/hashes and idempotent persistence.
- Implement document/attachment strategy interfaces, even if only initial formats are supported.

**Exit criteria:** representative emails produce deterministic, inspectable chunks with correct provenance.

### Milestone 3 — BGE-M3 embeddings

- Pin the model and tokenizer revisions.
- Implement the provider adapter.
- Add bounded batching and worker concurrency.
- Validate vector dimension, numeric values and normalisation.
- Persist embeddings in pgvector.
- Add uniqueness constraints and idempotent retries.

**Exit criteria:** repeated processing creates no duplicate embeddings; provider failures are recoverable.

### Milestone 4 — Lexical indexing

- Select and document the initial PostgreSQL text-search configuration.
- Populate `tsvector` representations.
- Add GIN index.
- Add HNSW vector index and initial tuning parameters.
- Test lexical and vector queries independently.

**Exit criteria:** lexical and vector candidate queries return expected test results with measured latency.

### Milestone 5 — Temporal workflows and lifecycle

- Implement `IndexResourceWorkflow` and activities.
- Consume `content.ready` through the durable event/outbox mechanism.
- Implement update and deletion workflows.
- Add generation checks and stale-worker protections.
- Emit `indexing.completed` through an indexing outbox.
- Add reconciliation.

**Exit criteria:** duplicate, delayed and out-of-order events cannot create duplicate or stale searchable representations.

### Milestone 6 — Reindexing and evaluation

- Implement profile-based backfills.
- Support parallel old/new embedding profiles.
- Implement active-profile switching and rollback.
- Create the judged evaluation corpus.
- Measure recall, ranking quality, latency, memory and storage.

**Exit criteria:** a new profile can be built and evaluated without disrupting the currently active profile.

### Milestone 7 — Production hardening

- Add metrics, tracing and privacy-safe structured logs.
- Add worker autoscaling or bounded deployment scaling.
- Test PostgreSQL cluster connection limits and HNSW maintenance.
- Test backup and restoration of chunks and embeddings.
- Document operational procedures for failed jobs, model outages and profile rollback.

**Exit criteria:** the service can process ongoing email changes, recover from failures and rebuild derived indexes from canonical extracted content.

---

## 18. Acceptance criteria for the Indexing Service

The milestone is complete when:

1. A persisted `content.ready` event triggers indexing for the correct user environment.
2. Email content is chunked with a versioned, deterministic strategy.
3. Each chunk retains source resource, content version, sequence and provenance.
4. BGE-M3 dense embeddings are generated in batches through a replaceable provider interface.
5. Embeddings are persisted in pgvector with explicit profile and dimension metadata.
6. PostgreSQL full-text representations are persisted and indexed.
7. Duplicate events and retries do not create duplicate chunks or vectors.
8. Updated content supersedes old generations correctly.
9. Deletion invalidates and eventually removes chunks and embeddings; stale workers cannot resurrect deleted content.
10. Reindexing under a new profile can run alongside the active profile.
11. Indexing data is isolated in the user's own PostgreSQL database and is covered by backup, restore and deletion policies.
12. A representative evaluation corpus and baseline retrieval metrics exist for the subsequent Retrieval API milestone.

---

## 19. Decisions to confirm during implementation

The following choices have initial defaults but should be confirmed through tests and benchmarks:

| Decision | Initial direction | Validation needed |
|---|---|---|
| BGE-M3 runtime | Local or private model-serving adapter | Throughput, memory, operational fit |
| Dense vector dimension | 1,024 expected | Confirm selected runtime output |
| Similarity | Cosine | Validate model configuration and retrieval quality |
| Vector index | HNSW | Compare build cost, recall and latency |
| HNSW parameters | Conservative defaults | Benchmark realistic per-user corpus sizes |
| Lexical configuration | Language-aware decision; `simple` as baseline | Test French/English and exact identifiers |
| Chunk size | 480 target, 700 maximum, 50–80 overlap | Evaluate Recall@10 and nDCG@10 |
| Vector precision | Float32 initially | Measure storage and quality before reducing precision |
| Different-dimension profiles | Dimension-specific storage/index strategy | Decide before introducing a different-dimensional model |
| Active profile | Explicit configuration per environment/resource type | Define rollback and activation policy |

---

## 20. Technical references

- [pgvector — PostgreSQL vector similarity search](https://github.com/pgvector/pgvector): vector types, HNSW, IVFFlat, filtering, iterative scans and indexing.
- [PostgreSQL Full Text Search](https://www.postgresql.org/docs/current/textsearch.html): `tsvector`, `tsquery`, text-search configurations and GIN indexes.
- [Temporal Python SDK](https://docs.temporal.io/develop/python): workflows, activities, workers, retries and durable orchestration.
- [BAAI BGE-M3](https://huggingface.co/BAAI/bge-m3): model card, supported retrieval modes and model artefacts. Pin an immutable revision for production.
- [Alembic documentation](https://alembic.sqlalchemy.org/): independent indexing schema migrations and version tracking.

---

**Core principle:** the Indexing Service converts versioned canonical content into versioned retrieval representations. It owns chunks, embeddings and lexical indexes, but it does not own source data or query-time retrieval. PostgreSQL and pgvector provide the initial unified persistence layer; the indexing contracts remain independent of the vector database implementation and embedding model.
