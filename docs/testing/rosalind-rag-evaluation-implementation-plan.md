# Rosalind RAG Evaluation Pipeline — Implementation Plan

**Status:** Proposed  
**Scope:** Email ingestion, retrieval, and MCP evaluation  
**Primary objective:** Establish whether Rosalind retrieves the correct email evidence through its MCP interface using EnronQA as the first retrieval benchmark, while validating the real ingestion path by seeding original Enron messages into an isolated Stalwart test mailbox. No generative LLM is used in the evaluation loop.

---

## 1. Objectives and non-goals

### 1.1 Objectives

Build a reproducible evaluation pipeline that can:

1. Prepare EnronQA into a reproducible email corpus and retrieval-query benchmark.
2. Build a dataset seeding utility that places matched original Enron messages into an isolated Stalwart test mailbox.
3. Import those messages through Rosalind's normal ingestion path and verify canonical records, chunks, metadata, and indexes.
4. Execute the same `search_emails` and `get_email` MCP tools available to an AI client, without invoking a generative model.
5. Compare returned emails against EnronQA's expected source emails and additional relevance judgements.
6. Measure retrieval relevance, ranking quality, latency, and reliability.
7. Compare lexical, semantic, and hybrid retrieval modes where supported.
8. Test MCP schemas, filters, pagination, authorization, and tenant isolation.
9. Produce repeatable reports so that retrieval changes can be evaluated against a stable baseline.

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

### 2.1 Start retrieval evaluation with EnronQA

Use EnronQA as the first retrieval benchmark because it provides mailbox-associated email records and pre-generated question/answer pairs. Prepare its email documents and benchmark annotations separately. Use development queries for iteration and reserve the test split for final measurements. The questions, gold answers, rationales, and other annotations must never be placed in Rosalind's searchable email corpus.

EnronQA's cleaned `email` text is not a substitute for original RFC 5322/MIME messages. For the ingestion test, obtain the corresponding original messages from the raw Enron corpus, match them using the dataset's mailbox/path metadata where possible, and seed those originals into Stalwart. Record match coverage and do not silently reconstruct missing originals from cleaned text.

### 2.2 Test the real ingestion path

Use actual original email messages stored in Stalwart. Build a repeatable seeding utility that imports the matched raw messages into a dedicated Stalwart test mailbox, then run Rosalind's normal production ingestion/synchronization pipeline. Do not insert rows or chunks directly into PostgreSQL. Direct database insertion may be useful for isolated unit tests, but it must not be used to construct the main benchmark corpus.

### 2.3 Test the MCP contract end to end

The primary functional and retrieval benchmark should invoke Rosalind through the MCP interface. This verifies the client-facing contract, authentication, account resolution, tool schemas, retrieval execution, and response serialization together.

Keep lower-level ingestion and retrieval tests as diagnostic layers. They help identify where a failure occurs, but they do not replace the MCP-level benchmark.

### 2.4 Keep the corpus and benchmark reproducible

Every benchmark run must identify:

- The corpus snapshot and manifest version.
- The ingestion/indexing configuration.
- The retrieval mode and parameters.
- The query set and qrels version.
- The Rosalind application revision.
- Relevant embedding model and index versions, when applicable.

### 2.5 Protect real email data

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
      EnronQA + raw Enron corpus
  (emails, mailbox/path mapping, queries)
           |                 |
           |                 +-----------------------> Evaluation annotations
           v
    Stalwart seeding utility
           |
           v
      Stalwart test mailbox
           |
           | normal sync / ingestion
           v
          Rosalind ingestion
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

The harness should have three complementary paths:

1. **Dataset preparation and seeding path:** prepare EnronQA documents/queries, match its email records to original Enron messages, and seed those messages into Stalwart through a dedicated importer.
2. **Ingestion validation path:** compare Stalwart source records against Rosalind's canonical stored records and indexed artefacts using read-only diagnostic access or existing application interfaces.
3. **MCP path (primary for retrieval evaluation):** authenticate and call `search_emails` / `get_email` through MCP, then compare returned email IDs with the EnronQA source-email labels and supplementary qrels.

Avoid introducing a second, benchmark-only implementation of ingestion or retrieval. The seeding utility populates Stalwart; it must not bypass Stalwart or Rosalind's normal ingestion pipeline.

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
│   ├── raw/                    # downloaded source data; local/private, not committed
│   ├── prepared/
│   │   └── enronqa-v1/
│   │       ├── manifest.json
│   │       ├── documents.jsonl
│   │       ├── development-queries.jsonl
│   │       ├── test-queries.jsonl
│   │       └── source-mapping.csv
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
│   │   ├── enronqa.py            # download/parse/prepare EnronQA splits
│   │   ├── match_source.py       # match EnronQA user/path to original messages
│   │   ├── seed_stalwart.py      # seed original messages into test mailboxes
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

## 5. Workstream A — EnronQA preparation, Stalwart seeding, and ingestion validation

This workstream establishes the initial benchmark corpus and builds the utility required to populate Rosalind's test environment. EnronQA is the starting retrieval benchmark; original Enron messages are the source material seeded into Stalwart. Keep benchmark annotations outside the searchable corpus.

### 5.1 Prepare EnronQA

Build a preparation utility that downloads and inspects the EnronQA dataset (including its development and test splits) and writes a versioned, reproducible local dataset. At minimum it must:

- Record dataset source, revision/version, split names, download timestamp, and checksums in a manifest.
- Inspect the schema and count rows, unique `(user, path)` pairs, duplicate email records, and question/answer counts per split.
- Deduplicate email documents across splits so the same source message is not imported multiple times.
- Preserve the original mailbox identity and path as source metadata.
- Extract benchmark queries and expected source-email references into separate files. Keep `questions`, `rephrased_questions`, `gold_answers`, rationales, and other annotations out of the searchable documents.
- Keep development queries separate from held-out test queries. Use development for iteration; do not tune against the test split.
- Produce a preparation report that records duplicate counts, missing fields, malformed records, and any excluded rows.

EnronQA's `email` field is cleaned text, not necessarily the original RFC 5322/MIME source. Do not treat it as a raw message or silently wrap it in a synthetic EML file for the main ingestion benchmark. Use the raw Enron corpus to locate corresponding original messages.

### 5.2 Match EnronQA records to original Enron messages

Use the EnronQA `user` and `path` values as initial matching keys against the raw Enron archive. Validate the matching logic on a sample before processing the full dataset. Where possible, also compare stable message identifiers and normalized content hashes.

Produce a source mapping with at least:

- EnronQA document ID.
- EnronQA mailbox/user and original path.
- Raw source file path.
- Source SHA-256.
- Match status and reason if unmatched or ambiguous.
- Stalwart email ID after seeding.
- Rosalind resource ID after ingestion.

Report match coverage explicitly. Do not silently substitute cleaned EnronQA text for a missing original message. Unmatched records may remain useful as benchmark metadata, but they cannot be used to claim that the original-message ingestion path was tested.

### 5.3 Build the Stalwart test-mailbox seeding utility

Implement a repeatable command-line utility that takes the prepared source mapping and original Enron message files and imports them into a dedicated, isolated Stalwart test environment. The importer must:

- Create or target an explicitly configured test account and mailbox; never target a production mailbox by default.
- Preserve each original RFC 5322/MIME message as faithfully as the supported Stalwart import interface allows.
- Use Stalwart's supported JMAP `Email/import` flow (upload the raw message as a blob, then import it into the target mailbox) or another documented supported import mechanism. Do not use SMTP delivery for bulk seeding.
- Disable outbound delivery in the test environment as an additional safeguard.
- Be idempotent: rerunning the same seed manifest must not create duplicate messages. Use source hashes and persisted mappings to detect prior imports.
- Support incremental/resumable batches, dry-run mode, configurable batch size, rate limiting, and clear error reporting.
- Record the returned Stalwart email ID and source-to-Stalwart mapping for every imported message.
- Preserve source mailbox identity. Initially seed one EnronQA user's mailbox for the pilot; later expand to several isolated test accounts/mailboxes to validate tenant isolation.
- Never import EnronQA questions, gold answers, rationales, or benchmark annotations into Stalwart.

Suggested CLI shape (final flags should follow the actual Stalwart/JMAP client implementation):

```bash
# Prepare the EnronQA dataset and query files
rosalind-eval dataset prepare-enronqa --output datasets/prepared/enronqa-v1

# Match prepared documents to original Enron EML messages
rosalind-eval dataset match-enron-source \
  --dataset datasets/prepared/enronqa-v1 \
  --raw-corpus /path/to/raw-enron

# Preview the import without changing Stalwart
rosalind-eval stalwart seed \
  --mapping datasets/prepared/enronqa-v1/source-mapping.csv \
  --mailbox enronqa-test \
  --dry-run

# Seed original messages into the isolated Stalwart test mailbox
rosalind-eval stalwart seed \
  --mapping datasets/prepared/enronqa-v1/source-mapping.csv \
  --mailbox enronqa-test \
  --batch-size 100
```

The seeding utility populates Stalwart only. Rosalind must then discover and ingest the messages through its normal synchronization/ingestion workflow.

### 5.4 Select corpus milestones

Start with one EnronQA user and approximately 100–500 matched original messages. This is the end-to-end pilot. After source matching, Stalwart import, Rosalind ingestion, and MCP retrieval all work, expand to multiple users and larger corpus sizes.

| Milestone | Approximate message count | Purpose |
|---|---:|---|
| Pilot | 100–500 | Validate source matching, seeding, ingestion, and end-to-end retrieval |
| Small | 1,000 | Pipeline smoke tests and schema validation |
| Medium | 10,000 | Retrieval relevance and filter tests |
| Large | 50,000+ | Scale, latency, and resource tests |
| Full selected corpus | As available | Final benchmark at representative scale |

The full EnronQA email set can be used as the broader benchmark corpus once import and infrastructure capacity have been established. Do not seed all available mailboxes at once.

### 5.5 Ensure corpus diversity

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

### 5.6 Capture a corpus manifest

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

### 5.7 Validate ingestion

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

### 5.8 Acceptance criteria for Workstream A

- EnronQA preparation is reproducible and produces a versioned manifest, deduplicated document list, and separate development/test query files.
- Raw-source matching reports matched, unmatched, and ambiguous EnronQA documents; no missing original messages are silently replaced with reconstructed EML.
- The seeding utility can dry-run, import, resume, and safely repeat a seed operation without creating duplicates.
- A pilot corpus is imported into an isolated Stalwart test mailbox without SMTP delivery or production mailbox access.
- The normal Rosalind ingestion pipeline can import it without manual database edits.
- Source/Stalwart/Rosalind count differences are fully explained.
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

## 7. Workstream C — EnronQA retrieval benchmark and relevance judgements

### 7.1 Use EnronQA as the first retrieval benchmark

Start with EnronQA's existing questions rather than writing the entire query set manually. Prepare the email corpus once, then use its development split for initial evaluation and retrieval tuning. Keep its test split held out for final measurements. Preserve the association between each question, its EnronQA mailbox/user, and its expected source email.

Before running queries, verify that each gold source email has been matched to an original Enron message, imported into Stalwart, ingested by Rosalind, and mapped to a Rosalind `resource_id`. Report unmatched or un-ingested gold documents separately; do not count them as retrieval misses without distinguishing the upstream data failure.

EnronQA may provide multiple questions or rephrasings associated with an email. Keep these relationships in the query metadata. Avoid treating near-identical rephrasings as independent evidence of broad generalization when reporting aggregate scores.

### 7.2 Add a small project-specific query set

Supplement EnronQA with 50–100 manually written queries for cases that the public dataset does not adequately cover: filters, multilingual messages, threads, long conversations, attachment metadata, negative queries, and more natural paraphrases. These queries should have manually reviewed qrels. Include a mixture of:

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

### 7.3 Create qrels (relevance judgements)

Treat each EnronQA source email associated with a question as a **known-positive target**, not automatically as an exhaustive list of every relevant email in that mailbox. Mark the associated source email as relevant after verifying the source-to-Rosalind mapping. Do not mark every other email as irrelevant unless it has actually been judged.

For this initial single-target subset, report Hit@K and reciprocal rank/MRR against the known-positive target. Do not describe those numbers as exhaustive Recall@K or Precision@K unless the qrels have been expanded through pooling and relevance assessment. To calculate graded nDCG and meaningful Precision/Recall, judge a candidate pool containing the union of results from the retrieval configurations being compared, plus the known EnronQA target.

For each judged query-document pair, use a four-grade scale:

| Grade | Meaning |
|---:|---|
| 0 | Not relevant |
| 1 | Marginally relevant; weak or incidental connection |
| 2 | Relevant; contains useful evidence for the query |
| 3 | Highly relevant; directly answers or strongly supports the information need |

Judgements should be at the email/resource level for user-facing evaluation. If retrieval returns chunks, map each chunk to its parent email before calculating email-level ranking metrics. Keep a separate chunk-level analysis if chunk ranking itself needs investigation.

Create qrels using a documented review process. For ambiguous queries, record a short rationale. For high-impact benchmark queries, consider independent review by a second person and resolve disagreements.

### 7.4 Prevent evaluation leakage

Split the query set into:

- **Development set:** may be used to tune chunking, retrieval parameters, weights, and ranking behaviour.
- **Held-out test set:** used for final comparisons and should not be repeatedly tuned against.

Keep the corpus snapshot fixed while comparing retrieval configurations. If the corpus changes, generate a new benchmark run linked to the new snapshot and reassess the qrels.

### 7.5 TREC-compatible files

Use standard information-retrieval artefacts:

- `qrels.tsv`: query ID, iteration, document/email ID, relevance grade.
- `run.trec`: query ID, Q0, document/email ID, rank, score, run tag.

Use a stable pseudonymous email/resource identifier in benchmark files. Keep the mapping to real Rosalind resource IDs in protected local storage if needed.

### 7.6 Retrieval metrics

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

### 7.7 Evidence@10

Define an explicit operational definition before using this metric. A practical first definition is the proportion of benchmark queries for which the top ten results contain at least one email judged relevant at grade 2 or 3. If the project needs a stronger evidence-sufficiency measure, define the minimum number or diversity of supporting emails per query and report that separately. Do not use the name without documenting the definition.

### 7.8 Acceptance criteria for Workstream C

- EnronQA development and test queries are prepared with stable IDs and mailbox/source-email associations.
- Every evaluated EnronQA gold document is mapped to a Rosalind resource ID, or is explicitly recorded as unavailable before retrieval.
- At least 50 additional project-specific queries have documented relevance judgements or an explicit no-relevant-result judgement.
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

### Milestone 1 — EnronQA preparation and Stalwart seeding utility

**Tasks**

- Download and inspect EnronQA; record the dataset revision, schema, split sizes, unique documents, and duplicates.
- Prepare a deduplicated email-document corpus and separate development/test query files.
- Match EnronQA `(user, path)` records to original messages in the raw Enron corpus and report match coverage.
- Implement an idempotent, resumable seeding utility using Stalwart's supported import interface, targeting only an isolated test mailbox/account.
- Seed a pilot of 100–500 original messages from one EnronQA user.
- Run Rosalind's normal ingestion process and validate source-to-Stalwart-to-Rosalind mappings.

**Deliverables**

- Versioned EnronQA preparation output and manifest.
- Source matching report and source-to-Stalwart/Rosalind mapping.
- Stalwart test-mailbox seeding CLI.
- Ingestion validation report for the pilot corpus.

**Exit criteria**

A pilot set of original messages is reproducibly seeded into Stalwart, ingested by Rosalind, and mapped to stable Rosalind resource IDs. Benchmark annotations remain outside the searchable corpus.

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

### Milestone 3 — EnronQA retrieval benchmark baseline

**Tasks**

- Execute EnronQA development queries through the MCP `search_emails` tool, scoped to the corresponding EnronQA test mailbox/user.
- Map expected source emails to Rosalind resource IDs and generate initial qrels.
- Add a small manually reviewed query/qrels set for Rosalind-specific scenarios not covered by EnronQA.
- Keep EnronQA test queries held out from parameter tuning.
- Implement MCP-based benchmark execution.
- Export TREC run files.
- Calculate Recall@K, Precision@K, MRR, and nDCG using `ir-measures`.
- Produce the initial baseline report.

**Deliverables**

- Prepared EnronQA query dataset and qrels.
- Supplementary Rosalind-specific query dataset and qrels.
- Benchmark runner.
- Baseline run files, metrics, and report.

**Exit criteria**

A benchmark run is repeatable, EnronQA source-email labels resolve to the imported corpus, and the report provides interpretable quality metrics.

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

1. **EnronQA revision and access method:** Which Hugging Face dataset revision will be pinned? Record the revision and checksums so future runs use the same source.
2. **Raw Enron source:** Which raw Enron corpus distribution will be used to locate original messages corresponding to EnronQA `user`/`path` records? Confirm format, provenance, and licence.
3. **Source matching policy:** What constitutes an unambiguous match between an EnronQA cleaned email and an original message? Record unmatched/ambiguous records; do not fabricate original messages.
4. **Stalwart isolation:** Which dedicated test instance, account(s), and mailbox(es) will receive seeded messages? Never default to production.
5. **Seeding interface:** Use Stalwart JMAP `Email/import` or another supported import API. Confirm the exact API/version and authentication requirements before implementing the importer.
6. **Tenant mapping:** Initially map one EnronQA user to one isolated Rosalind test account/mailbox; expand to several users to test tenant isolation.
7. **MCP test identity:** Which dedicated OAuth client and test account will the harness use? Do not reuse a human's long-lived interactive token for automated tests.
8. **Retrieval modes:** Which modes are currently implemented and exposed by `search_emails`? Benchmark only those confirmed by the implementation and `mode_effective` response.
9. **Evaluation unit:** Use email/resource IDs as the primary judged document; retain chunk-level diagnostics to understand chunk retrieval behaviour.
10. **Data retention:** Where will raw snapshots, snippets, and benchmark outputs live, who can access them, and when will they be deleted?

---

## 15. Definition of done for the first useful release

The first useful version of the evaluation pipeline is complete when:

- EnronQA is pinned, prepared, deduplicated, and accompanied by a manifest and separate development/test query files.
- A source-matching utility maps EnronQA email records to original raw Enron messages and reports match coverage.
- An idempotent seeding utility imports a pilot set of original messages into an isolated Stalwart test mailbox.
- Rosalind ingests those messages through its normal pipeline, and source-to-Stalwart-to-Rosalind mappings are validated.
- A Python MCP client can discover and invoke `search_emails` and `get_email` without a generative model.
- MCP functional, filter, pagination, and basic authorization tests run automatically.
- EnronQA development queries can be executed against the corresponding imported mailbox, with gold source emails mapped to Rosalind resource IDs.
- A supplementary set of at least 50 project-specific labelled queries has documented qrels.
- The harness exports TREC run files and computes Recall@K, Precision@K, MRR, and nDCG.
- A baseline report is generated and can be reproduced from saved artefacts.
- Sensitive corpus data and credentials are kept out of source control and external evaluation services.

At that point, Rosalind will have a measurable baseline for ingestion correctness, MCP behaviour, and retrieval quality. Subsequent improvements can be assessed empirically without involving a slow generative model.
