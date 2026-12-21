# Rosalind RAG Evaluation Pipeline — Implementation Plan

**Status:** Proposed  
**Scope:** Email ingestion, retrieval, and MCP evaluation  
**Primary objective:** Establish whether Rosalind reliably ingests real Stalwart emails and retrieves the correct email evidence through its MCP interface, without using a generative LLM.

---

## 1. Objectives and non-goals

### 1.1 Objectives

Build a reproducible evaluation pipeline that can:

1. Import a representative mailbox from Stalwart using Rosalind's normal ingestion path.
2. Verify that source messages are correctly represented in Rosalind's canonical data model, chunks, metadata, and indexes.
3. Execute searches through the same `search_emails` and `get_email` MCP tools available to an AI client.
4. Compare returned results against human-labelled relevance judgements.
5. Measure retrieval relevance, ranking quality, latency, and reliability.
6. Compare lexical, semantic, and hybrid retrieval modes where supported.
7. Test MCP schemas, filters, pagination, authorization, and tenant isolation.
8. Produce repeatable reports so that retrieval changes can be evaluated against a stable baseline.

### 1.2 Explicit non-goals for this phase

Do not include:

- Qwen, DeepSeek, or another generative model in the evaluation loop.
- LLM-generated answers or LLM-as-a-judge evaluation.
- Agent orchestration or prompt engineering.
- LLM query rewriting or LLM-based reranking.
- Automatic answer-quality scoring.

The evaluation target is the retrieved evidence, not a generated answer. Embedding models may still be used by Rosalind's semantic or hybrid retrieval implementation; embedding generation is not answer generation.

---

## 2. Evaluation principles

### 2.1 Test the real ingestion path

Use actual emails stored in Stalwart. Import them through Rosalind's production ingestion pipeline rather than inserting rows or chunks directly into PostgreSQL. Direct database insertion may be useful for isolated unit tests, but it must not be used to construct the main benchmark corpus.

### 2.2 Test the MCP contract end to end

The primary functional and retrieval benchmark should invoke Rosalind through the MCP interface. This verifies the client-facing contract, authentication, account resolution, tool schemas, retrieval execution, and response serialization together.

Keep lower-level ingestion and retrieval tests as diagnostic layers. They help identify where a failure occurs, but they do not replace the MCP-level benchmark.

### 2.3 Keep the corpus and benchmark reproducible

Every benchmark run must identify:

- The corpus snapshot and manifest version.
- The ingestion/indexing configuration.
- The retrieval mode and parameters.
- The query set and qrels version.
- The Rosalind application revision.
- Relevant embedding model and index versions, when applicable.

### 2.4 Protect real email data

The benchmark corpus contains personal and potentially sensitive information.

- Use a dedicated test account or an isolated test environment populated from a controlled mailbox snapshot.
- Keep raw messages, extracted content, query sets, and result files in controlled local or private storage.
- Do not commit raw email content, access tokens, credentials, or unredacted result snippets to Git.
- Use restricted filesystem/database permissions and encrypt stored snapshots where appropriate.
- Do not send corpus contents to external evaluation services.
- Use stable pseudonymous identifiers in benchmark artefacts where possible.
- Document retention and deletion procedures for snapshots and generated reports.

The benchmark must preserve enough email content to make retrieval testing meaningful. Redaction should not remove the terms or relationships needed by the query set.

---

## 3. Target architecture

```text
                  Stalwart
              (source mailbox)
                     |
                     | controlled mailbox snapshot / sync
                     v
          Rosalind production ingestion
                     |
                     v
        Canonical messages and metadata
                     |
                     v
          Extraction / normalization
                     |
                     v
                 Chunking
                     |
           +---------+----------+
           |                    |
           v                    v
      Lexical index        Embeddings / vector index
           |                    |
           +---------+----------+
                     |
                     v
           Rosalind retrieval service
                     |
                     v
              Rosalind MCP
         search_emails / get_email
                     |
                     v
             Evaluation harness
       +-------------+--------------+
       |             |              |
       v             v              v
   MCP tests     Retrieval run   Security tests
                     |
                     v
             Metrics and reports
```

The harness should have two complementary paths:

1. **MCP path (primary):** authenticate and call `search_emails` / `get_email` through MCP.
2. **Ingestion validation path:** compare Stalwart source records against Rosalind's canonical stored records and indexed artefacts using read-only diagnostic access or existing application interfaces.

Avoid introducing a second, benchmark-only implementation of ingestion or retrieval.

---

## 4. Repository and package structure

Start with a small Python evaluation package. It can live in a separate repository (`rosalind-evaluation`) or in a clearly isolated directory in the Rosalind repository. Prefer a separate package if the backend's dependency graph would otherwise become coupled to benchmark tooling.

Proposed structure:

```text
rosalind-evaluation/
├── README.md
├── pyproject.toml
├── config/
│   ├── local.example.toml
│   └── benchmark.example.toml
├── datasets/
│   ├── manifests/
│   │   └── <snapshot-id>.json
│   ├── queries/
│   │   ├── development.jsonl
│   │   └── test.jsonl
│   └── qrels/
│       ├── development.tsv
│       └── test.tsv
├── src/rosalind_eval/
│   ├── config.py
│   ├── corpus/
│   │   ├── snapshot.py
│   │   ├── manifest.py
│   │   └── validate.py
│   ├── mcp/
│   │   ├── client.py
│   │   └── scenarios.py
│   ├── benchmark/
│   │   ├── run.py
│   │   ├── trec.py
│   │   ├── metrics.py
│   │   └── report.py
│   └── security/
│       └── scenarios.py
├── tests/
│   ├── test_corpus_validation.py
│   ├── test_mcp_schema.py
│   ├── test_search_filters.py
│   ├── test_get_email.py
│   ├── test_pagination.py
│   ├── test_retrieval.py
│   └── test_authorization.py
└── results/                 # local/generated; do not commit sensitive data
    ├── runs/
    └── reports/
```

The layout is a starting point, not a requirement to implement every module immediately. Keep dataset content and generated results out of source control unless they are synthetic or explicitly approved for versioning.

---

## 5. Workstream A — Stalwart corpus and ingestion validation

### 5.1 Select the test mailbox

Use a dedicated Stalwart test account or a controlled snapshot of a real mailbox. It should contain enough variety to exercise extraction, threading, filters, chunking, and retrieval.

Suggested corpus milestones:

| Milestone | Approximate message count | Purpose |
|---|---:|---|
| Small | 1,000 | Pipeline smoke tests and schema validation |
| Medium | 10,000 | Retrieval relevance and filter tests |
| Large | 50,000+ | Scale, latency, and resource tests |
| Full snapshot | Representative full mailbox | Final realistic evaluation |

These are progressive targets. Use the available mailbox size and infrastructure capacity to determine the actual final corpus size.

### 5.2 Ensure corpus diversity

Record coverage for at least the following characteristics:

- Short and long messages.
- Plain-text and HTML messages.
- Long threads and quoted replies.
- Forwarded messages.
- Multiple senders and recipients.
- Attachments and attachment metadata.
- Different date ranges and time zones.
- Different languages, if present in the mailbox.
- Duplicate or near-duplicate messages.
- Similar subjects with different content.
- Empty, malformed, or unusually encoded fields.
- Emails with relevant terms in the subject, body, sender, or recipient.

Use synthetic fixtures only to cover edge cases that do not occur in the real corpus. Keep synthetic fixtures identifiable so they are not confused with real mailbox data.

### 5.3 Capture a corpus manifest

For each snapshot, generate a manifest containing at least:

- Snapshot ID and creation timestamp.
- Source Stalwart account identifier in a protected or pseudonymous form.
- Source mailbox/folder scope.
- Source message count.
- Stable source message identifiers or protected hashes.
- Snapshot extraction method and version.
- Rosalind ingestion run identifier.
- Ingestion configuration/version.
- Counts of imported, skipped, rejected, and failed messages.
- Counts of generated chunks and processed attachments.

Do not place message bodies, credentials, or access tokens in the manifest.

### 5.4 Validate ingestion

Run the normal Rosalind ingestion pipeline against the snapshot and validate:

| Area | Validation |
|---|---|
| Completeness | Source and imported message counts reconcile; all exclusions are explained |
| Identity | Each imported message maps to the expected source message |
| Idempotency | Re-running ingestion does not create duplicate messages or chunks |
| Metadata | Subject, sender, recipients, participants, dates, and folder/state metadata are correct |
| Time handling | Timestamps and time zones are normalized consistently |
| Content | Text and HTML extraction preserve searchable content |
| Threads | Thread associations and parent/reply relationships are preserved where available |
| Attachments | Attachment metadata and content-processing status are recorded correctly |
| Chunking | Chunks are traceable to the source message and retain expected text/order |
| Indexing | Every eligible message/chunk is represented in the appropriate indexes |
| Reprocessing | Updates and deletions do not leave stale or duplicate index records |

Produce an ingestion validation report with counts, exceptions, and a sample of record-level mismatches.

### 5.5 Acceptance criteria for Workstream A

- The corpus snapshot is reproducible and has a manifest.
- The normal ingestion pipeline can import it without manual database edits.
- Source/import count differences are fully explained.
- Idempotency has been demonstrated.
- Metadata, message content, threading, and chunk traceability checks pass for the agreed sample and aggregate checks.
- Failed or skipped messages are observable rather than silently discarded.

---

## 6. Workstream B — MCP functional and contract tests

### 6.1 MCP test client

Implement a small asynchronous Python client using the official MCP Python SDK. It should:

- Connect to the configured Rosalind MCP endpoint.
- Authenticate using a dedicated test OAuth client or a securely supplied test token.
- Initialize an MCP session.
- Discover tools and inspect their input schemas.
- Call tools and capture structured results and errors.
- Close the session cleanly.

Do not hard-code access tokens in source files or command history. Load credentials from a local secret store or environment variables, and never print them in test logs.

### 6.2 Tool discovery and schema validation

At test startup, verify that the MCP server exposes the expected tools and arguments.

Expected tools:

- `search_emails`
- `get_email`

Validate required and optional arguments against the actual published MCP schema. In particular, ensure `search_emails.query` is a string when provided, not a nested object. Treat the live MCP schema as the contract; do not duplicate assumptions from a prompt or an old test fixture.

### 6.3 Functional scenarios for `search_emails`

Automate at least these scenarios:

| Scenario | Expected behaviour |
|---|---|
| Basic query | Valid query returns a valid structured response |
| Empty/no-match query | Returns a valid empty result set, not an internal error |
| Sender filter | Results satisfy the sender constraint |
| Recipient filter | Results satisfy the recipient constraint |
| Participant filter | Results involve the specified participant |
| Date lower bound | Results respect `date_from` |
| Date upper bound | Results respect `date_before` |
| Attachment filter | Results match the requested attachment condition |
| Thread filter | Results are limited to the requested thread where supported |
| Combined filters | All applicable constraints are enforced together |
| Limit | Returned result count respects the requested limit |
| Pagination | Cursor continuation has no unintended gaps or repeats |
| Invalid input | Invalid types and malformed values produce controlled validation errors |
| Mode selection | Requested and effective retrieval modes are reported consistently |

Test `keywords`, `mode`, `cursor`, and other arguments according to the current published tool schema and implementation semantics.

### 6.4 Functional scenarios for `get_email`

Test:

- Retrieve an email using a valid `resource_id` returned by `search_emails`.
- Verify the returned message identity and metadata.
- Verify that the returned body corresponds to the source email.
- Verify thread and attachment information where included in the contract.
- Request an unknown or malformed resource ID.
- Request an email belonging to another account and verify denial without data leakage.
- Verify that `email:search` alone does not grant `get_email` access if the intended policy requires `email:read`.

### 6.5 MCP response validation

Validate response shape and semantic consistency, not just whether the call returned successfully.

For search responses, inspect fields such as:

- `request_id`
- `mode_effective`
- `results`
- `resource_id` and `chunk_id`
- `subject`, `sender`, `recipients`, and `sent_at`
- `matched_in`, `chunk_kind`, `score`, and `snippet`
- `applied_filters`
- `warnings`
- `next_cursor`

The exact required fields should follow the current Rosalind MCP contract. Optional fields may be null; the harness should distinguish an allowed null from a missing or malformed field.

### 6.6 Acceptance criteria for Workstream B

- MCP initialization and tool discovery succeed using the test client.
- Tool names and input schemas match the expected contract.
- Search, retrieval, filters, limits, and pagination tests pass.
- Errors are controlled and diagnostically useful.
- Authorization and account-isolation scenarios pass.
- Test output contains no credentials or unintended email body disclosure.

---

## 7. Workstream C — Retrieval benchmark and relevance judgements

### 7.1 Build a query set

Start with 50–100 queries. Each query should have a stable ID, query text, intended scenario, and relevant filters. Include a mixture of:

- Exact keyword queries.
- Subject searches.
- Sender/recipient searches.
- Topic and concept searches using natural paraphrases.
- Queries involving multiple concepts.
- Date-constrained queries.
- Thread-specific queries.
- Queries whose evidence appears in a long email or a later thread reply.
- Queries with multiple relevant emails.
- Queries expected to return no relevant evidence.
- Multilingual queries where the corpus supports them.

Queries should reflect plausible user information needs, not only terms copied from the email text. Avoid constructing every query from a single obvious word in the target email; that makes the benchmark artificially easy.

### 7.2 Create qrels (relevance judgements)

For each query, label candidate emails using a four-grade scale:

| Grade | Meaning |
|---:|---|
| 0 | Not relevant |
| 1 | Marginally relevant; weak or incidental connection |
| 2 | Relevant; contains useful evidence for the query |
| 3 | Highly relevant; directly answers or strongly supports the information need |

Judgements should be at the email/resource level for user-facing evaluation. If retrieval returns chunks, map each chunk to its parent email before calculating email-level ranking metrics. Keep a separate chunk-level analysis if chunk ranking itself needs investigation.

Create qrels using a documented review process. For ambiguous queries, record a short rationale. For high-impact benchmark queries, consider independent review by a second person and resolve disagreements.

### 7.3 Prevent evaluation leakage

Split the query set into:

- **Development set:** may be used to tune chunking, retrieval parameters, weights, and ranking behaviour.
- **Held-out test set:** used for final comparisons and should not be repeatedly tuned against.

Keep the corpus snapshot fixed while comparing retrieval configurations. If the corpus changes, generate a new benchmark run linked to the new snapshot and reassess the qrels.

### 7.4 TREC-compatible files

Use standard information-retrieval artefacts:

- `qrels.tsv`: query ID, iteration, document/email ID, relevance grade.
- `run.trec`: query ID, Q0, document/email ID, rank, score, run tag.

Use a stable pseudonymous email/resource identifier in benchmark files. Keep the mapping to real Rosalind resource IDs in protected local storage if needed.

### 7.5 Retrieval metrics

Use `ir-measures` for standard ranking metrics where possible.

Initial metrics:

| Metric | Purpose |
|---|---|
| Recall@5 | Fraction of relevant emails retrieved in the first five |
| Recall@10 | Fraction of relevant emails retrieved in the first ten |
| Precision@10 | Fraction of the first ten results judged relevant |
| MRR | Rank of the first relevant result, averaged across queries |
| nDCG@10 | Ranking quality with graded relevance judgements |

Report macro averages across queries and, where useful, results grouped by scenario. Clearly define how queries with no relevant documents are handled for each metric.

Also report diagnostics not captured by the headline metrics:

- Duplicate chunks from the same email in the top K.
- Number of unique emails represented in the top K.
- Empty or low-information snippets.
- Results with unexpected or missing metadata.
- Query failures and timeouts.
- Search mode and applied filters.

### 7.6 Evidence@10

Define an explicit operational definition before using this metric. A practical first definition is the proportion of benchmark queries for which the top ten results contain at least one email judged relevant at grade 2 or 3. If the project needs a stronger evidence-sufficiency measure, define the minimum number or diversity of supporting emails per query and report that separately. Do not use the name without documenting the definition.

### 7.7 Acceptance criteria for Workstream C

- At least 50 labelled queries exist for the initial baseline.
- Each query has documented relevance judgements or an explicit no-relevant-result judgement.
- Development and held-out test sets are separate.
- The harness produces valid TREC run files and qrels.
- Metrics are reproducible from saved run files and qrels.
- A baseline report includes aggregate and per-scenario results.

---

## 8. Workstream D — Compare retrieval modes and optimize

### 8.1 Establish a baseline first

Run the same fixed query set and corpus against each supported mode:

1. Lexical / keyword retrieval.
2. Semantic retrieval.
3. Hybrid retrieval.

Only compare modes that Rosalind actually supports. Record the effective mode returned by the MCP tool rather than assuming the requested mode was applied.

### 8.2 Keep experiments controlled

Change one variable at a time where possible. Candidate variables include:

- Chunk size and overlap.
- Lexical retrieval parameters.
- Embedding model/version.
- Vector similarity and retrieval depth.
- Hybrid fusion strategy and weights.
- Metadata filtering behaviour.
- Deduplication or parent-email aggregation.
- Optional reranking, if implemented without a generative LLM.

For each experiment, save the complete configuration and run file. Do not overwrite the baseline.

### 8.3 Interpret failures by category

When a relevant email is missing or poorly ranked, classify the likely cause:

- Ingestion or extraction failure.
- Text normalization issue.
- Relevant content not present in generated chunks.
- Chunk boundary problem.
- Lexical retrieval failure.
- Embedding/semantic retrieval failure.
- Hybrid fusion or ranking failure.
- Filter implementation error.
- MCP serialization or response truncation.
- Evaluation query or qrels ambiguity.

This classification prevents changes to ranking parameters from masking upstream data problems.

### 8.4 Acceptance criteria for Workstream D

- A baseline exists for every supported retrieval mode.
- Each experiment is reproducible and changes a documented variable.
- Improvements are assessed on development data first and confirmed on held-out test data.
- Regressions are visible by query category, not hidden by a single aggregate score.

---

## 9. Workstream E — Performance, scale, and reliability

After functional correctness and retrieval relevance have a baseline, measure system performance at progressively larger corpus sizes.

Record:

| Measurement | Definition |
|---|---|
| Ingestion throughput | Messages imported per unit time |
| Chunking throughput | Chunks produced per unit time |
| Embedding throughput | Embeddings generated per unit time, if applicable |
| Index/storage growth | Database and index size by corpus milestone |
| Search latency | End-to-end MCP search duration |
| p50 / p95 latency | Median and tail latency across repeated searches |
| Error rate | Failed calls divided by total calls |
| Resource use | CPU, memory, and relevant database/index resource metrics |

Test warm and cold conditions separately where practical. Distinguish initial ingestion from incremental sync; a small number of new or changed emails should not require a complete mailbox re-ingestion unless that is an explicit design constraint.

Do not set arbitrary performance targets before measuring the current system. Establish a baseline, then agree service-level targets based on expected mailbox size and hardware.

---

## 10. Workstream F — Security and multi-tenancy

Security scenarios should be included in the automated suite from the beginning.

Test at least:

- A token resolves to the intended account.
- A user cannot search another user's emails.
- A user cannot retrieve another user's email by guessing or obtaining a resource ID.
- `email:search` does not implicitly authorize `get_email` when `email:read` is required.
- Revoking a connector grant prevents subsequent calls.
- Unauthorized results do not leak through snippets, counts, warnings, pagination cursors, or error details.
- Invalid or expired tokens are rejected consistently.
- Internal database credentials, Stalwart credentials, and service tokens never appear in MCP responses or logs.

Use separate test users/accounts with deliberately distinct fixture emails to prove tenant isolation. A test that only checks HTTP status is insufficient; inspect response bodies and metadata for cross-account leakage.

---

## 11. Test execution and CI strategy

### 11.1 Test layers

Run tests at different frequencies:

| Layer | Examples | Frequency |
|---|---|---|
| Unit | Parsers, normalization, chunk mapping, metric calculations | Every code change |
| Ingestion integration | Stalwart import, idempotency, canonical data validation | On ingestion changes and scheduled runs |
| MCP integration | Tool discovery, schema, search, get, filters, pagination | Every MCP/backend change |
| Retrieval benchmark | Fixed queries, qrels, TREC runs, metrics | On retrieval/index changes and before releases |
| Security integration | Scope enforcement, revocation, tenant isolation | Every authz/MCP change and before releases |
| Scale/performance | Large corpus, latency, resource use | Scheduled or before major releases |

### 11.2 CI considerations

CI should use a small, non-sensitive synthetic fixture corpus for fast deterministic tests. Tests against actual Stalwart snapshots should run in a protected environment, not a public CI runner, unless the corpus has been explicitly sanitized and approved.

The full benchmark should be runnable locally or in a private environment with one command and a versioned configuration.

### 11.3 Suggested command interface

A possible CLI shape is:

```bash
# Validate a corpus manifest and source/import reconciliation
rosalind-eval corpus validate --manifest datasets/manifests/<snapshot-id>.json

# Run MCP contract tests
rosalind-eval mcp test --config config/local.toml

# Execute the retrieval benchmark
rosalind-eval benchmark run --queries datasets/queries/test.jsonl --mode hybrid

# Calculate metrics from saved run and qrels
rosalind-eval benchmark evaluate \
  --run results/runs/<run-id>.trec \
  --qrels datasets/qrels/test.tsv

# Generate a report
rosalind-eval report --run-id <run-id>
```

These commands are proposed interfaces; implement only after the package structure and configuration model are agreed.

---

## 12. Benchmark run artefacts and reporting

Each benchmark run should create an immutable run directory containing:

```text
results/runs/<run-id>/
├── run.json             # corpus, app revision, index, model and config metadata
├── requests.jsonl       # query IDs and non-sensitive request parameters
├── responses.jsonl      # structured MCP responses; snippets handled as sensitive data
├── run.trec             # ranked document results
├── errors.jsonl         # failures and timeouts
├── metrics.json         # aggregate and per-query metrics
└── report.md            # concise human-readable summary
```

Treat `responses.jsonl` as sensitive because it may contain real email snippets. Store it only in protected local/private storage. The TREC run and qrels should use pseudonymous document IDs and should not contain message bodies.

The report should include:

- Corpus snapshot and ingestion summary.
- Rosalind revision and retrieval/index configuration.
- Query set and qrels versions.
- Retrieval mode and effective mode.
- Aggregate metrics.
- Per-scenario metrics.
- Latency percentiles and error rate.
- Failed queries and likely failure categories.
- Comparison against the previous baseline.
- Known limitations and follow-up work.

---

## 13. Proposed implementation sequence

The work should proceed in the following order. Do not optimize retrieval before verifying ingestion and the MCP contract.

### Milestone 1 — Reproducible Stalwart corpus

**Tasks**

- Choose a dedicated test account or mailbox snapshot.
- Define how to extract or snapshot the source mailbox without modifying the original.
- Generate a corpus manifest.
- Import via the normal Rosalind ingestion path.
- Implement source-versus-import validation.
- Verify idempotency and chunk traceability.

**Deliverables**

- Controlled corpus snapshot.
- Versioned manifest.
- Ingestion validation command and report.

**Exit criteria**

The source mailbox and Rosalind corpus reconcile, and any exclusions or errors are explained.

### Milestone 2 — MCP integration test suite

**Tasks**

- Implement an MCP SDK client using a dedicated test identity.
- Discover tools and validate input schemas.
- Test `search_emails` and `get_email`.
- Test filters, limits, pagination, validation failures, and error handling.
- Test scopes, connector grant revocation, and tenant isolation.

**Deliverables**

- Automated MCP test suite.
- Machine-readable test results.

**Exit criteria**

The client-facing MCP contract behaves as expected, including negative authorization cases.

### Milestone 3 — Retrieval benchmark baseline

**Tasks**

- Write 50–100 representative queries.
- Identify candidate relevant emails and create graded qrels.
- Split development and held-out test queries.
- Implement MCP-based benchmark execution.
- Export TREC run files.
- Calculate Recall@K, Precision@K, MRR, and nDCG using `ir-measures`.
- Produce the initial baseline report.

**Deliverables**

- Query dataset and qrels.
- Benchmark runner.
- Baseline run files, metrics, and report.

**Exit criteria**

A benchmark run is repeatable and provides interpretable quality metrics.

### Milestone 4 — Retrieval experiments

**Tasks**

- Compare lexical, semantic, and hybrid modes.
- Inspect low-recall and poorly ranked queries.
- Test chunking and ranking parameters systematically.
- Record each configuration and run.
- Confirm improvements against held-out queries.

**Deliverables**

- Experiment history.
- Comparative retrieval report.
- Recommended retrieval configuration with evidence.

**Exit criteria**

The selected configuration improves or appropriately balances retrieval quality without hiding regressions.

### Milestone 5 — Scale and production-readiness assessment

**Tasks**

- Increase corpus size through the agreed milestones.
- Measure ingestion and search performance.
- Test incremental sync and re-indexing behaviour.
- Run the complete security suite.
- Document operational limits and unresolved defects.

**Deliverables**

- Scale and performance report.
- Security test report.
- Production-readiness findings and follow-up backlog.

**Exit criteria**

The system has measured behaviour at representative mailbox scale, and critical correctness, security, and retrieval defects are understood.

---

## 14. Initial decisions to make before implementation

Resolve these decisions first; keep the rest of the plan stable until evidence suggests a change is needed.

1. **Corpus source:** Which Stalwart account or mailbox snapshot will be used? Prefer a dedicated test account populated from a controlled real-mailbox snapshot.
2. **Isolation:** Will ingestion and evaluation run against a separate Rosalind test deployment/database, or a dedicated isolated tenant in the existing environment? Prefer separate test infrastructure where feasible.
3. **Snapshot mechanism:** Which supported Stalwart/JMAP/IMAP export or sync mechanism will produce the snapshot? Use the method closest to production ingestion.
4. **MCP test identity:** Which dedicated OAuth client and test account will the harness use? Do not reuse a human's long-lived interactive token for automated tests.
5. **Retrieval modes:** Which modes are currently implemented and exposed by `search_emails`? Benchmark only those confirmed by the implementation and `mode_effective` response.
6. **Evaluation unit:** Use email/resource IDs as the primary judged document; retain chunk-level diagnostics to understand chunk retrieval behaviour.
7. **Data retention:** Where will raw snapshots, snippets, and benchmark outputs live, who can access them, and when will they be deleted?

---

## 15. Definition of done for the first useful release

The first useful version of the evaluation pipeline is complete when:

- A real Stalwart mailbox snapshot can be imported through Rosalind's normal ingestion pipeline.
- The corpus has a manifest and passes ingestion validation.
- A Python MCP client can discover and invoke `search_emails` and `get_email` without a generative model.
- MCP functional, filter, pagination, and basic authorization tests run automatically.
- There are at least 50 labelled retrieval queries with documented qrels.
- The harness exports TREC run files and computes Recall@K, Precision@K, MRR, and nDCG.
- A baseline report is generated and can be reproduced from saved artefacts.
- Sensitive corpus data and credentials are kept out of source control and external evaluation services.

At that point, Rosalind will have a measurable baseline for ingestion correctness, MCP behaviour, and retrieval quality. Subsequent improvements can be assessed empirically without involving a slow generative model.
