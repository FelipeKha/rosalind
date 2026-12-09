# Rosalind — RAG End-to-End Testing Implementation Plan

**Status:** Proposed  
**Scope:** Project R — source synchronisation through retrieval evidence  
**Primary objective:** Prove that data stored in a user's real Stalwart mailbox can be read through JMAP, synchronised and transformed by the real Rosalind pipeline, and returned correctly and only to that user through the Retrieval API.

## 1. Objectives

Build a repeatable E2E test suite that exercises the production-shaped RAG path using real infrastructure components and synthetic mailbox data.

The suite must prove that:

1. Rosalind reads mailbox data through Stalwart's supported JMAP interface. It does not read Stalwart's private database or object store directly.
2. The source-integration service captures the original message and persists the expected canonical source records.
3. Content processing extracts message bodies and supported attachments without losing the raw evidence.
4. Indexing produces deterministic, traceable chunks and valid lexical/vector index records.
5. The Retrieval API returns the expected evidence for structured, lexical, semantic and hybrid requests.
6. Identity and environment resolution are server-side. One user cannot retrieve another user's data by manipulating request parameters.
7. Updates, retries, deletion, stale work and workflow replay preserve the system's lifecycle and idempotency invariants.

The primary acceptance boundary is the **Retrieval API `SearchResponse`**. The LLM answer-generation path is outside this suite's main boundary and should have a separate set of tests for context construction, answer faithfulness, abstention and citation validation.

## 2. Scope and non-goals

### In scope

- Real Stalwart mailbox instances for at least two isolated test users.
- JMAP-based source synchronisation.
- Raw RFC 5322 message capture and object storage.
- Canonical source persistence.
- MIME and attachment extraction.
- Chunking, embedding and lexical/vector indexing.
- Real PostgreSQL with the required `pgvector` and `pg_search` extensions.
- Real object storage and Temporal orchestration.
- Authenticated requests to the actual Retrieval API.
- Tenant isolation, lifecycle and recovery scenarios.
- A deterministic synthetic corpus and a small retrieval gold set.

### Explicitly out of scope

- Evaluating LLM-generated answer quality. This belongs in the RAG answer-service evaluation suite.
- Testing SMTP deliverability, DKIM/SPF/DMARC, spam filtering or public MX behaviour. Those belong to the Email Service test suite. An optional SMTP-seeded test can be added later to verify the complete mail-delivery-to-RAG path.
- Reading or writing Stalwart's private database to seed or retrieve messages.
- Directly seeding Rosalind's `source`, `content` or `indexing` schemas in an E2E test.
- Treating mocked PostgreSQL, in-memory search, or mocked Stalwart as evidence of E2E correctness.
- Benchmarking retrieval backends. Benchmarking remains a separate evaluation concern.

## 3. Architectural boundary

The E2E path should follow the actual service boundaries:

```mermaid
flowchart TB
    Test[pytest E2E runner]
    KC[Keycloak test realm]
    Control[Control-plane API and registry]

    subgraph Mail[Email Service — isolated test users]
        SA[Stalwart — Alice]
        SB[Stalwart — Bob]
    end

    subgraph Rag[Project R — real services]
        SI[Source integration / JMAP]
        CP[Content processing]
        IDX[Indexing]
        RET[Retrieval API]
    end

    subgraph Storage[Real persistence]
        OBJ[(S3-compatible object storage)]
        DB[(ParadeDB / PostgreSQL\nsource · content · indexing)]
        TEMP[Temporal]
    end

    Test --> KC
    Test --> Control
    Test --> SA
    Test --> SB
    Test --> SI
    Test --> RET

    KC --> Control
    Control --> SA
    Control --> SB
    SI -->|JMAP| SA
    SI -->|JMAP| SB
    SI --> OBJ
    SI --> DB
    SI --> TEMP
    TEMP --> CP
    CP --> OBJ
    CP --> DB
    CP --> TEMP
    TEMP --> IDX
    IDX --> DB
    RET --> DB
```

The test runner may inspect durable database state to determine readiness and to assert intermediate persistence invariants. It must not create source, extracted-content, chunk or embedding rows directly. Test data enters through Stalwart; the actual services create every downstream representation.

The test must use the same identity and environment-resolution path as a normal request. A caller-supplied account ID, source-account ID, environment ID, tenant header or mailbox identifier must never be treated as proof of authorization.

## 4. Test environment

Use an isolated Docker Compose-based environment for the initial implementation. Keep the environment close to the existing local deployment topology; do not introduce Kubernetes or a separate test-only application architecture.

### Required services

| Component | Test implementation | Requirement |
|---|---|---|
| Keycloak | Dedicated test realm | Real JWT issuance and validation |
| Control plane | Actual API and required worker/provisioning path | Real account and environment resolution |
| Stalwart | One isolated instance per test user | Real JMAP endpoint and mailbox state |
| Source integration | Actual service/worker | No mocked JMAP client in E2E |
| Content processing | Actual worker | Real MIME and attachment parsers |
| Indexing | Actual worker | Real chunking and index persistence |
| Retrieval | Actual FastAPI service | Requests made through its HTTP boundary |
| PostgreSQL | Production-compatible ParadeDB image | `pgvector`, `pg_search`, real migrations and indexes |
| Object storage | SeaweedFS or the configured S3-compatible implementation | Real raw-message and artifact writes/reads |
| Temporal | Dedicated test server | Actual workflow/activity orchestration |

Use the repository's normal service images and configuration wherever practical. Test configuration should change endpoints, credentials, resource limits and model locations, not replace application behaviour.

### Isolation

Each E2E run must have a unique run identifier and isolated resources. At minimum:

- Dedicated test Keycloak realm or isolated test clients/users.
- Dedicated control-plane test records and per-user environments.
- Separate Stalwart instances and their associated persistence for Alice and Bob.
- Separate Rosalind data environments for Alice and Bob.
- Unique object-store buckets/prefixes and database names or isolated databases.
- A dedicated Temporal namespace/task-queue strategy that prevents test-run interference.

Do not share mutable test mailboxes or data environments across parallel CI jobs. Parallel execution is safe only when each worker receives independent identities, mail environments, data environments, object prefixes and workflow identifiers.

### Test profiles

Implement two profiles, with explicit differences in what they prove.

**Profile 1 — `e2e-fast`**

- Runs the real Stalwart, JMAP connector, processing workers, indexing service, PostgreSQL, object storage, Temporal, authentication and Retrieval API.
- Uses the actual lexical index and database extensions.
- Runs the real embedding path for the core semantic smoke test when execution cost permits. If a deterministic test embedding adapter is introduced for pipeline-plumbing tests, mark those tests clearly and do not count them as semantic retrieval-quality evidence.
- Intended for required CI checks on relevant pull requests.

**Profile 2 — `e2e-full`**

- Uses the pinned BGE-M3 model revision and the production embedding configuration.
- Exercises dense, lexical and hybrid retrieval, plus the configured reranker when enabled.
- Runs the complete golden retrieval set and quality thresholds.
- Intended for changes to ingestion, chunking, embeddings, indexing or retrieval, and for scheduled regression runs.

A test using fixture vectors is not a substitute for validating the real embedding model and semantic retrieval path. Reports must identify the profile and model/profile revisions used.

## 5. Synthetic mailbox corpus

Create a deterministic synthetic corpus. Do not use real user emails or personal data.

Suggested repository layout:

```text
eval/
└── e2e/
    └── email/
        ├── corpus/
        │   ├── users/
        │   │   ├── alice/
        │   │   │   ├── messages/
        │   │   │   └── attachments/
        │   │   └── bob/
        │   │       ├── messages/
        │   │       └── attachments/
        │   └── manifest.yaml
        ├── questions/
        │   ├── structured.yaml
        │   ├── lexical.yaml
        │   ├── semantic.yaml
        │   └── hybrid.yaml
        └── expected/
            ├── ingestion.yaml
            ├── retrieval.yaml
            └── isolation.yaml
```

### Corpus coverage

The initial corpus should include:

| Fixture | Coverage |
|---|---|
| Simple plain-text email | Basic source capture and body extraction |
| HTML email | HTML-to-text normalisation |
| Multipart email | Plain-text/HTML selection and preservation |
| Email with PDF attachment | Attachment identification and PDF text extraction |
| Email with DOCX attachment | Office document extraction |
| Email with XLSX attachment | Spreadsheet extraction |
| Long email body | Multi-chunk indexing and retrieval |
| Multi-message thread | Per-message resources and quoted history policy |
| Unicode and accented text | Character handling and lexical retrieval |
| Multiple recipients and CC | Metadata and participant handling |
| Mailbox move | Membership synchronisation |
| Flag/read-state changes | Metadata-only incremental sync |
| Trash transition | Trash is not permanent deletion |
| Permanent destruction | Tombstone and derived-data retirement |
| Unsupported/oversized attachment | Explicit terminal extraction status and safe limits |

Use unique sentinel values in selected messages. For example:

```text
Project reference: ROSALIND-E2E-ALICE-INV-2026-001
Invoice amount: EUR 1,847.50
Supplier: Acme Industrial Supplies
Due date: 2026-11-30
```

Bob's mailbox must contain different sentinel values. The test corpus must make accidental cross-user retrieval unambiguous.

### Corpus manifest

For each message, store enough expected information to verify every pipeline boundary:

- Fixture ID and owner/test user.
- Raw RFC 5322 fixture path and expected SHA-256.
- Expected mailbox and relevant mailbox metadata.
- Expected subject, sender, recipients and dates.
- Expected extracted body text or stable expected text fragments.
- Expected attachments and extraction status.
- Expected relevant source resource and generation relationships after ingestion.
- Expected retrieval questions and relevant email IDs.

Do not hard-code generated JMAP IDs in the corpus. The setup fixture should maintain a mapping from stable fixture IDs to IDs returned by Stalwart, and expose that mapping to the assertions.

### Seeding rules

- Insert messages into Stalwart through a supported boundary, such as JMAP import or a test SMTP delivery path where mail-delivery integration is deliberately under test.
- The RAG connector must discover and fetch messages through JMAP.
- Never write directly to Stalwart's private database or object store.
- Never insert canonical source, extracted content, chunk or embedding rows as test setup.

For the first RAG-focused milestone, use the simplest supported Stalwart fixture-insertion mechanism. Add SMTP ingress as a separate optional scenario rather than making it a prerequisite for every RAG test.

## 6. E2E suite structure

Keep tests separated by service boundary and concern, even when the test environment runs the full vertical stack. This makes failures attributable and diagnostics useful.

Suggested layout:

```text
tests/
├── unit/
├── integration/
└── e2e/
    ├── conftest.py
    ├── config.py
    ├── environment.py
    ├── clients/
    │   ├── keycloak.py
    │   ├── control_plane.py
    │   ├── stalwart_jmap.py
    │   ├── temporal.py
    │   ├── database_observer.py
    │   └── retrieval.py
    ├── fixtures/
    │   ├── identities.py
    │   ├── mailboxes.py
    │   ├── corpus.py
    │   └── expected_state.py
    ├── ingestion/
    │   ├── test_initial_sync.py
    │   ├── test_incremental_sync.py
    │   ├── test_raw_capture.py
    │   ├── test_content_processing.py
    │   └── test_indexing.py
    ├── retrieval/
    │   ├── test_list_search.py
    │   ├── test_lexical_search.py
    │   ├── test_semantic_search.py
    │   ├── test_hybrid_search.py
    │   └── test_pagination.py
    ├── security/
    │   ├── test_tenant_isolation.py
    │   ├── test_authentication.py
    │   ├── test_scope_narrowing.py
    │   └── test_environment_resolution.py
    ├── lifecycle/
    │   ├── test_mailbox_changes.py
    │   ├── test_trash_and_deletion.py
    │   ├── test_reprocessing.py
    │   ├── test_generation_fencing.py
    │   └── test_failure_recovery.py
    └── support/
        ├── polling.py
        ├── assertions.py
        └── diagnostics.py
```

Adjust the exact location to match existing package conventions. Avoid creating a parallel test framework if the repository already has reusable fixtures or pytest infrastructure.

## 7. Test cases and assertions

### 7.1 Source integration: Stalwart → `source`

Exercise the real JMAP connector against a real Stalwart instance.

Test cases:

1. Initial mailbox and email synchronisation.
2. Pagination over more records than one JMAP page.
3. Initial sync state followed by draining changes since the base state.
4. Raw RFC 5322 message download and capture.
5. Object storage write and content hash verification.
6. Canonical email and mailbox-membership persistence.
7. Metadata-only changes such as flags and mailbox membership.
8. Email update/content change detection.
9. Permanent destruction and tombstone creation.
10. Duplicate sync triggers, retries and restart after interruption.

Assertions:

- Every seeded message is represented once in the correct user's `source.emails`.
- Source metadata matches the JMAP representation and fixture manifest.
- Raw message bytes are preserved and their SHA-256 matches the fixture.
- Raw objects are stored under the correct user's object-store boundary.
- Mailbox relationships and metadata reflect the current JMAP state.
- Repeating the same sync is idempotent.
- Trash is not interpreted as permanent destruction.
- A destroyed resource receives the expected tombstone/lifecycle state.
- The connector never reads Stalwart's private persistence directly.

### 7.2 Content processing: raw source → `content`

Exercise the actual MIME parser and attachment extractors.

Test cases:

- Plain-text body selection.
- HTML-to-text conversion and preservation of original HTML where applicable.
- Multipart message handling.
- Character encoding and Unicode handling.
- Quoted history and signatures according to the current product policy.
- PDF, DOCX and XLSX extraction.
- Unsupported attachment handling.
- Oversized or malformed attachment handling.
- Retry after a transient extraction failure.
- Reprocessing with the same profile and with a changed processing profile.

Assertions:

- The expected active extracted representation exists for each supported fixture.
- Extracted text matches stable expected content or expected fragments.
- Attachment metadata and extraction statuses are correct.
- Original raw evidence remains available after parser failures.
- Extraction run, extracted content and outbox state are transactionally consistent.
- Re-running the same processing version is idempotent.
- Writes are fenced by source generation and lifecycle.

### 7.3 Indexing: extracted content → `indexing`

Exercise actual chunking, embedding and persistence.

Test cases:

- Deterministic chunking for fixed content and profile.
- Long messages that generate multiple chunks.
- Contextual prefixes and token-budget enforcement.
- Chunk provenance and resource-generation relationships.
- Embedding generation and profile metadata.
- Lexical index availability.
- Duplicate indexing events and retries.
- Reindex with a new chunking/embedding profile.
- Activation and rollback of profiles where supported.
- Rejection of stale-generation work.

Assertions:

- Chunk IDs and text are deterministic for the same source, content and profile inputs.
- Chunk token counts satisfy the configured target and hard maximum.
- Every chunk links to the expected resource, content ID and source generation.
- Embedding dimensions, profile and text hash are correct.
- No stale embedding is eligible: the embedding hash must match the current chunk text hash.
- Lexical index queries can find exact sentinel terms.
- Replaying indexing does not create duplicate logical chunks or embeddings.
- Superseded or deleted generations are not active or retrievable.

Do not make tests depend on exact vector floating-point equality across different hardware/runtime versions. Assert profile, dimensions, finiteness, normalisation constraints where configured, and retrieval behaviour instead.

### 7.4 Retrieval: request → `SearchResponse`

Call the actual Retrieval HTTP API using a real bearer token. Do not call internal search functions directly in this suite.

Cover all supported modes:

| Mode | Example request | Main assertions |
|---|---|---|
| Structured / LIST | List messages from a known sender or date range | Correct records, filters, totals and keyset pagination |
| Lexical | Search for an exact sentinel reference | Exact-match recall and correct evidence metadata |
| Semantic | Search for a paraphrase of an email's meaning | Relevant email appears within the configured cutoff |
| Hybrid | Search for a concept plus a distinctive entity or phrase | Relevant evidence is returned using the combined path |

For every search mode, assert:

- Expected resource/email IDs are returned.
- No unexpected user's resources are returned.
- Evidence text contains the expected content or stable fragment.
- Sender, recipient, subject, date, mailbox and other exposed metadata are correct.
- Chunk/source/content provenance is consistent.
- Scores and ordering are present and deterministic where the contract guarantees determinism.
- Filters narrow the candidate set and cannot expand the caller's scope.
- Stale vectors and unavailable resources are excluded.
- Pagination cursors work and are bound to the query/plan fingerprint and index version.
- Warnings are correct when optional retrieval components degrade or are skipped.

Do not assert exact semantic rank ordering unless the test is explicitly a ranking regression test. Use quality metrics and thresholds for semantic/hybrid ranking.

### 7.5 Tenant isolation and authorization

Create at least two users, Alice and Bob, with distinct Keycloak subjects, mailboxes and Rosalind data environments. Their corpora must contain distinct sentinel identifiers.

Test cases:

| Scenario | Expected behaviour |
|---|---|
| Alice searches her own unique reference | Alice's evidence is returned |
| Bob searches his own unique reference | Bob's evidence is returned |
| Alice searches Bob's unique reference | No Bob evidence is returned |
| Alice supplies Bob's environment ID | Cannot select or access Bob's environment |
| Alice supplies Bob's source-account ID | Cannot expand Alice's authorised scope |
| Alice alters a tenant/environment header | Resolved environment remains Alice's |
| Missing, invalid or expired token | Request is rejected |
| Suspended account | Request fails closed |
| Environment not ready or unavailable | Request fails closed |
| Environment lookup is missing or ambiguous | Request fails closed |
| Client-supplied filters are broader than authorised scope | Server-side scope still applies |

The strongest negative assertion is not merely that the response is empty. Also assert that no query is issued against the other user's database/environment when the architecture allows the test observer to verify that boundary without changing application behaviour.

### 7.6 Lifecycle, deletion and recovery

Test the source lifecycle and asynchronous fencing rules end to end.

Scenarios:

1. Move a message between mailboxes and verify membership metadata updates without unnecessary re-extraction.
2. Change flags and verify metadata updates without reprocessing the body.
3. Move a message to Trash and verify it follows the defined visibility policy without being treated as permanent deletion.
4. Permanently destroy a message and verify it becomes unavailable to retrieval immediately, before physical cleanup completes.
5. Trigger deletion while an older processing/indexing activity is delayed; verify stale work cannot resurrect the resource.
6. Update a message and verify the new generation becomes active only after its derived data is durable.
7. Replay outbox events and retry Temporal activities; verify idempotency.
8. Restart a worker during processing and verify recovery without duplicate or partially visible records.

Assertions must distinguish immediate logical unavailability from eventual physical cleanup.

## 8. Asynchronous orchestration and readiness

The pipeline is asynchronous and orchestrated by Temporal. Tests must wait for durable business-state conditions, not arbitrary delays and not merely workflow start/return.

Do not use fixed sleeps such as:

```python
await sync_mailbox()
await asyncio.sleep(10)
response = await search(...)
```

Implement bounded polling helpers with explicit predicates and useful timeout diagnostics. For example:

```python
await wait_until(
    lambda: source_email_is_captured(email_id),
    timeout=30,
)

await wait_until(
    lambda: extracted_content_is_ready(email_id),
    timeout=60,
)

await wait_until(
    lambda: indexing_is_complete(email_id),
    timeout=120,
)

response = await retrieval_client.search(
    token=alice_token,
    query="ROSALIND-E2E-ALICE-INV-2026-001",
)
```

The helper should:

- Use a monotonic deadline.
- Poll with bounded backoff or a short fixed interval.
- Return immediately when the predicate succeeds.
- Include the last observed state and relevant IDs in timeout errors.
- Never include message bodies, attachment text, tokens or credentials in logs.

Where practical, expose a test observer that reads the existing durable status tables. It must be read-only and must not introduce test-only state transitions into application code.

Workflow completion alone is not sufficient. The readiness predicate should verify the durable state required by the next stage, including the expected generation/profile and absence of a terminal failure.

## 9. Pytest fixtures and environment lifecycle

Create a small harness responsible for provisioning, seeding, waiting, querying and teardown.

Recommended fixture responsibilities:

| Fixture | Responsibility |
|---|---|
| `e2e_environment` | Starts/stops the isolated Compose stack or attaches to a CI-managed stack |
| `keycloak_client` | Obtains tokens for provisioned test identities |
| `test_users` | Creates or provisions Alice and Bob through the supported identity/control-plane path |
| `mail_environments` | Waits for each user's Stalwart environment to become ready |
| `mailbox_seed` | Imports the synthetic corpus through a supported Stalwart boundary |
| `source_sync` | Starts the real source-account sync workflow |
| `pipeline_ready` | Waits for required durable pipeline states |
| `retrieval_client` | Makes authenticated HTTP calls to the Retrieval API |
| `db_observer` | Read-only access for readiness and intermediate assertions |
| `e2e_diagnostics` | Collects safe logs, state summaries and workflow identifiers on failure |

### Setup sequence

1. Generate a unique `E2E_RUN_ID`.
2. Start or attach to the isolated infrastructure.
3. Apply the actual migrations for the relevant services.
4. Create test identities in the dedicated Keycloak realm.
5. Use the supported onboarding/control-plane path to provision the users and their mail environments.
6. Wait for both Stalwart environments and Rosalind data environments to become ready.
7. Seed Alice's and Bob's mailboxes through a supported interface.
8. Trigger or resume the real source synchronisation workflows.
9. Wait for raw capture, content extraction and indexing readiness.
10. Execute ingestion, retrieval, isolation and lifecycle assertions.
11. Collect diagnostics on failure.
12. Tear down only resources owned by the current run.

Do not use direct SQL inserts to bypass the identity/control-plane path in the full-stack E2E profile. A lower-level component integration test may create narrower fixtures, but it must be labelled as such and must not be presented as full-stack E2E coverage.

## 10. Evaluation and pass criteria

Keep three kinds of results separate.

### A. Ingestion correctness

Binary assertions against known fixtures:

- Expected messages captured.
- Raw hashes match.
- Expected extracted representations exist.
- Attachment statuses match.
- Expected chunks and provenance exist.
- No duplicate logical records after retries.
- Correct generation and lifecycle state.

### B. Retrieval functional correctness

For structured and lexical tests, use explicit expected IDs and stable assertions. For semantic and hybrid tests, use a small gold set with relevant resource IDs and acceptable cutoffs.

Suggested metrics:

- Recall@k.
- Precision@k.
- MRR.
- nDCG@k.
- Filtered-search Recall@k.

Set thresholds only after establishing a baseline on the pinned corpus, model, tokenizer, chunking profile, embedding profile and reranker configuration. Store those versions alongside the evaluation result. Do not silently relax thresholds when a model or index profile changes; record and review the new baseline.

### C. Security correctness

Security assertions are hard pass/fail gates, not aggregate quality metrics:

- Zero cross-tenant evidence.
- Zero access when authentication or environment resolution fails.
- No client parameter can widen the server-resolved scope.
- Deleted/unavailable resources are not returned.
- No credentials or personal content appear in logs, traces, workflow history or test diagnostics.

## 11. Diagnostics and failure reporting

A failed E2E run should identify the failing boundary without exposing personal content.

Collect, where available:

- E2E run ID and test name.
- Fixture IDs and generated resource IDs.
- Account/environment identifiers (non-secret test IDs only).
- Temporal workflow and activity identifiers.
- Source/content/indexing lifecycle statuses.
- Source generations, profile IDs and content hashes.
- Counts of captured emails, extracted contents, attachments, chunks and embeddings.
- Retrieval strategy, warnings, candidate counts and timings.
- Relevant service logs with content redaction enabled.

Never collect or print:

- Access/refresh tokens or credentials.
- Raw MIME messages.
- Email bodies or attachment text.
- Embedding vectors.
- Prompt/context payloads containing personal content.

On failure, preserve enough run metadata to reproduce the issue. If a dedicated debug mode is needed, it must remain synthetic-data-only and must not weaken normal privacy controls.

## 12. CI strategy

### Pull request checks

Run the `e2e-fast` profile for changes affecting source integration, content processing, indexing, retrieval, identity/environment resolution or their shared contracts. Keep the suite deterministic and bounded.

Recommended required groups:

- One-user vertical ingestion-to-retrieval smoke test.
- Real lexical retrieval against a sentinel.
- Real structured/LIST retrieval.
- Two-user isolation negative test.
- Deletion/unavailability test.

### Full regression

Run `e2e-full` when embedding, chunking, ranking, reranking or retrieval semantics change, and on a scheduled cadence. It must use pinned model/tokenizer revisions and the real embedding path.

### CI hygiene

- Pin container images by version or digest.
- Pin model and tokenizer revisions.
- Cache model artefacts without sharing mutable model state between jobs.
- Use unique run IDs, resource names and object prefixes.
- Apply explicit job-level timeouts and cleanup hooks.
- Upload safe diagnostics and evaluation summaries as CI artefacts.
- Ensure teardown is idempotent and only removes run-owned resources.
- Do not let a failed cleanup hide the original test failure.

## 13. Implementation phases

### Phase 1 — Minimal vertical slice

**Goal:** Prove one email can travel from a real Stalwart mailbox to the Retrieval API.

Tasks:

1. Add the E2E Compose profile and configuration.
2. Add a dedicated Keycloak test realm/client configuration.
3. Provision one test user and wait for the real Stalwart and data environments.
4. Add a supported mailbox seeding helper.
5. Seed three plain-text emails, one with a unique sentinel.
6. Trigger the real JMAP source sync.
7. Add bounded readiness predicates for raw capture, extraction and indexing.
8. Call the real Retrieval API with a real test JWT.
9. Assert the exact expected email, sentinel text and provenance are returned.
10. Add reliable teardown and safe failure diagnostics.

**Exit criteria:** A clean environment can be provisioned from scratch; one seeded Stalwart email is captured, processed, indexed and returned by an authenticated Retrieval API request without direct writes to Rosalind data schemas.

### Phase 2 — Content and ingestion coverage

**Goal:** Validate realistic mailbox content and source synchronisation behaviour.

Tasks:

1. Add HTML and multipart fixtures.
2. Add PDF, DOCX and XLSX attachments.
3. Add long messages, threads, Unicode and metadata-rich messages.
4. Add pagination and incremental-sync cases.
5. Verify raw hash preservation and object-store ownership.
6. Add malformed, unsupported and oversized attachment cases.
7. Add duplicate sync/retry tests.

**Exit criteria:** The supported corpus is ingested with correct source metadata, raw evidence, extraction results and terminal statuses.

### Phase 3 — Indexing and retrieval coverage

**Goal:** Prove each retrieval mode operates on real persisted data.

Tasks:

1. Assert deterministic chunks and provenance.
2. Assert embedding profile, dimensions and hash consistency.
3. Verify BM25 exact-term retrieval.
4. Add LIST/structured retrieval and pagination assertions.
5. Add semantic and hybrid queries using the pinned BGE-M3 model.
6. Establish a small gold question set and initial metric baselines.
7. Add warning and reranker-degradation assertions where applicable.

**Exit criteria:** Structured and lexical tests pass deterministically; semantic and hybrid tests meet reviewed quality thresholds on the pinned configuration.

### Phase 4 — Multi-user isolation and authorization

**Goal:** Prove the server-side identity-to-environment boundary.

Tasks:

1. Provision Alice and Bob through the supported control-plane path.
2. Seed distinct mailboxes and sentinel values.
3. Obtain real tokens for both identities.
4. Test own-data retrieval and cross-user negative retrieval.
5. Tamper with environment/source-account parameters and tenant headers.
6. Test invalid/expired tokens and non-ready/suspended environments.
7. Verify server-side scope is applied to every retrieval strategy.

**Exit criteria:** All cross-user and unauthorised-access tests pass with zero cross-tenant evidence.

### Phase 5 — Lifecycle, concurrency and recovery

**Goal:** Prove retries and asynchronous work cannot create stale or resurrected evidence.

Tasks:

1. Test mailbox moves and metadata-only changes.
2. Test Trash separately from permanent deletion.
3. Verify immediate retrieval exclusion after destruction.
4. Delay or replay work to exercise source-generation fencing.
5. Replay outbox events and retry Temporal activities.
6. Restart workers during processing and verify recovery.
7. Test reprocessing and index-profile changes.

**Exit criteria:** Replays and retries are idempotent; stale work cannot supersede newer state or resurrect deleted data.

### Phase 6 — CI hardening and operating procedure

**Goal:** Make the suite a reliable regression gate.

Tasks:

1. Define `e2e-fast` and `e2e-full` commands.
2. Pin images, models, tokenizers and test corpus versions.
3. Add per-run resource isolation and concurrency limits.
4. Add safe diagnostic artefacts and deterministic cleanup.
5. Establish CI triggers and required checks.
6. Document local execution, troubleshooting and baseline updates.

**Exit criteria:** E2E runs reliably from a clean checkout in CI and locally, failures identify the affected boundary, and no sensitive fixture content or credentials leak into logs or artefacts.

## 14. Definition of done

The RAG E2E test suite is considered implemented when:

- [ ] A clean test environment can be started and torn down repeatably.
- [ ] At least two test users receive isolated Stalwart and Rosalind data environments.
- [ ] Synthetic messages enter Stalwart through a supported interface.
- [ ] The actual connector reads mailbox data through JMAP.
- [ ] Raw message capture and SHA-256 preservation are verified.
- [ ] MIME and supported attachment extraction are verified.
- [ ] Chunking, provenance, embedding metadata and lexical indexing are verified.
- [ ] The actual Retrieval API is exercised with real authenticated requests.
- [ ] Structured, lexical, semantic and hybrid paths have appropriate tests.
- [ ] Cross-tenant access and manipulated scope parameters are rejected.
- [ ] Trash, permanent deletion, generation fencing and retry behaviour are covered.
- [ ] Asynchronous readiness uses bounded durable-state predicates rather than arbitrary sleeps.
- [ ] Full-model semantic tests use pinned BGE-M3/tokenizer revisions and reviewed thresholds.
- [ ] Diagnostics contain no tokens, credentials, raw messages, extracted content, vectors or prompts.
- [ ] CI executes the required profile and cleans up run-owned resources reliably.

## 15. Engineering rules

1. **Seed Stalwart, not Rosalind tables.** The pipeline must create every downstream record itself.
2. **Use JMAP for source reads.** Never couple the RAG connector to Stalwart's private persistence format.
3. **Use real persistence and search extensions.** In-memory substitutes do not validate the deployed search path.
4. **Use the public Retrieval API.** E2E tests must exercise authentication, environment resolution, scope enforcement and response assembly.
5. **Observe, do not interfere.** Database observers are read-only and exist for readiness and intermediate assertions only.
6. **Make asynchronous completion explicit.** Wait for durable state with bounded timeouts.
7. **Separate ingestion correctness from retrieval quality.** A retrieval miss must be diagnosable as ingestion, extraction, indexing or search failure.
8. **Treat isolation as a hard security invariant.** A single cross-tenant result fails the suite.
9. **Keep the primary suite independent of the LLM.** Test answer generation and citation validation separately.
10. **Keep the corpus synthetic and versioned.** The same fixtures should support E2E regression and offline retrieval evaluation.

## 16. Related design references

Use the current Rosalind design as the architectural source of truth, especially:

- `DESIGN.md` — project boundaries, identity, control registry, data environment and invariants.
- `docs/features/source_ingestion/` — source integration, content processing and indexing service specifications.
- `docs/features/rag/rosalind-rag-implementation-plan.md` — RAG service and answer flow.
- `docs/email_rag.md` — offline pipeline and online retrieval details.
- `eval/` — existing synthetic corpora and retrieval gold sets, where present.

Relevant design principles: Stalwart remains authoritative; the RAG reads through JMAP; raw evidence is captured before interpretation; derived data is versioned and rebuildable; events contain identifiers and hashes rather than content; retrieval resolves identity and environment server-side; and deletion/lifecycle checks apply to every query.
