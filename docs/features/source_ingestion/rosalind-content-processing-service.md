# Rosalind — Content Processing Service

**Status:** Implementation specification  
**Scope:** Email content extraction and normalisation, including attachment text extraction  
**Upstream dependency:** Source Integration Service  
**Downstream dependency:** Indexing Service  
**Initial source:** Stalwart, accessed through the Source Integration Service  
**Initial deployment:** Python worker(s), PostgreSQL and SeaweedFS, orchestrated by Temporal

---

## 1. Objective

Build a Content Processing Service that transforms captured source content into structured, normalised and versioned canonical content that downstream services can index.

The service consumes source records and raw message snapshots produced by the Source Integration Service. It parses MIME messages, extracts email bodies and attachment content, normalises text, persists derived representations and emits durable events when processing is complete.

The service must remain independent of retrieval and model technologies. It must not depend on BGE-M3, pgvector, Elasticsearch, Haystack, an LLM or a particular RAG framework.

### 1.1 Outcome

For each eligible email, Rosalind should be able to retrieve:

- Canonical email metadata from the existing email resource records.
- The original raw message through its object-storage reference.
- Parsed MIME structure and extraction diagnostics.
- Original plain-text and HTML body alternatives where present.
- Normalised body text suitable for downstream indexing.
- Attachment metadata and extracted text for supported formats.
- Provenance and the exact parser/normalisation versions used.

The raw message remains unchanged. Extracted content is derived data and can be regenerated from the captured source content.

### 1.2 Design principles

1. **Source ownership:** Stalwart remains authoritative for mailbox and email state.
2. **No retrieval coupling:** extraction must work without an embedding model or search engine.
3. **Preserve evidence:** retain the raw message and original body alternatives; do not silently discard information.
4. **Version transformations:** parser and normalisation changes must allow controlled reprocessing.
5. **Idempotency:** retrying the same processing request must not create duplicate artifacts.
6. **Per-user isolation:** all persistence and object-storage operations target the correct user's Rosalind environment.
7. **Bounded processing:** malformed or unusually large input must not exhaust worker resources.
8. **Provenance:** every derived artifact must be traceable to its source resource and source generation.

---

## 2. Scope and boundaries

### 2.1 In scope

- Consume a durable event indicating that a raw email message has been captured.
- Load canonical email metadata and the raw MIME object.
- Parse MIME structure and headers required for content extraction.
- Extract `text/plain` and `text/html` body alternatives.
- Select a preferred body representation and create normalised text.
- Preserve original body alternatives and record normalisation metadata.
- Identify inline resources and attachments.
- Persist attachment metadata and content-addressed object references where binaries are retained or copied by policy.
- Extract text from an initial set of document formats.
- Persist extraction results and diagnostics in PostgreSQL.
- Emit a `content.ready` event for downstream indexing.
- Support retries, reprocessing, cancellation, stale-generation checks and deletion propagation.
- Expose operational status and processing errors.

### 2.2 Out of scope

| Capability | Owner / future milestone |
|---|---|
| Source polling, JMAP state management and mailbox synchronisation | Source Integration Service |
| Raw-message acquisition from Stalwart | Source Integration Service |
| Chunking | Indexing Service |
| Embedding generation | Indexing Service |
| Vector persistence and similarity search | Indexing Service / data plane |
| Full-text search indexes | Indexing Service |
| Hybrid retrieval and reranking | Retrieval Service |
| LLM summarisation or classification | Later intelligence capability |
| OCR and image understanding | Later extension |
| Advanced quoted-history or signature removal | Later, opt-in processing strategy after evaluation |
| Cross-source identity resolution | Later platform capability |

### 2.3 Service boundary

The Content Processing Service owns transformation of captured source content into canonical derived content. It does not own the original email, mailbox state, source checkpoints or source deletion decisions.

It may maintain processing status and derived-content versions in the user's Rosalind PostgreSQL database. It must not write RAG-specific data into Stalwart's database.

---

## 3. High-level architecture

```mermaid
flowchart TD
    A[Source Integration Service] --> B[Raw message captured]
    B --> C[Transactional outbox event]
    C --> D[Temporal processing workflow]
    D --> E[Load canonical email and generation]
    E --> F[Fetch raw MIME from SeaweedFS]
    F --> G[MIME parser]
    G --> H[Body extraction]
    G --> I[Attachment identification]
    H --> J[Text normalisation]
    I --> K[Attachment extraction workers]
    J --> L[Persist extracted content]
    K --> L
    L --> M[Persist processing result and diagnostics]
    M --> N[Emit content.ready]
    N --> O[Indexing Service]
```

### 3.1 Components

| Component | Responsibility |
|---|---|
| Processing event handler | Receives or consumes the upstream raw-capture event and starts the workflow idempotently |
| Temporal workflow | Coordinates processing stages, retries, cancellation and status |
| MIME parser | Parses the captured RFC 5322/MIME message |
| Body extractor | Selects and extracts plain-text and HTML alternatives |
| Normaliser | Produces a consistent text representation without destroying originals |
| Attachment inspector | Identifies attachments, inline resources, MIME types and metadata |
| Attachment extractors | Extract text from supported file types |
| Persistence adapter | Stores versioned content, attachments and run metadata in PostgreSQL |
| Object-storage adapter | Reads raw messages and stores permitted derived artifacts in SeaweedFS |
| Event publisher | Publishes durable downstream events through the outbox pattern |

### 3.2 Deployment model

Start with one Python codebase and independently executable worker processes. Do not create a network microservice for each parser or normalisation step.

The Processing Service can be deployed as a separate worker pool from connector and indexing workers. CPU-heavy attachment parsing can be scaled independently from the rest of the system when needed.

---

## 4. Input contract with Source Integration Service

The Content Processing Service should start only after the Source Integration Service has durably captured the raw message.

### 4.1 Required event

Introduce an event such as:

`source.email.raw_captured`

The event should contain identifiers and references, not the email body or raw MIME bytes.

Suggested envelope:

```json
{
  "event_id": "uuid",
  "event_type": "source.email.raw_captured",
  "event_version": 1,
  "tenant_id": "uuid",
  "source_account_id": "uuid",
  "resource_id": "uuid",
  "source_resource_id": "string",
  "source_generation": 12,
  "source_content_hash": "sha256:...",
  "raw_object_key": "...",
  "occurred_at": "2026-12-01T10:00:00Z"
}
```

The exact event schema should be shared through a versioned contract package. `tenant_id` is routing/security context; it must not be trusted as the sole authorization mechanism. The worker must resolve the user's environment through trusted service configuration or the environment registry.

### 4.2 Input invariants

Before processing, verify:

- The source account and resource belong to the target user's environment.
- The canonical email exists.
- The resource is not deleted or otherwise ineligible for processing.
- The event's source generation is still current.
- The raw object exists and is the object recorded by the source integration layer.
- The source content hash matches the captured metadata where such verification is available.

If the event is stale, acknowledge it without producing new content. If the object is temporarily unavailable, retry. If the object is permanently missing or corrupt, record a terminal processing failure for investigation.

### 4.3 Upstream contract requirements

The Source Integration Service must:

- Persist the raw object before publishing `source.email.raw_captured`.
- Persist the event in the same PostgreSQL transaction as the state that makes the object available, using a transactional outbox.
- Include a stable Rosalind resource ID and monotonically increasing resource generation.
- Publish a new event when the source content changes and a new raw snapshot is captured.
- Publish or otherwise propagate deletion and disconnection events.

---

## 5. Processing workflow

### 5.1 Workflow stages

```mermaid
flowchart TD
    A[raw_captured event] --> B[Start or signal workflow]
    B --> C[Validate resource and generation]
    C --> D[Load raw MIME object]
    D --> E[Parse MIME tree]
    E --> F[Extract body alternatives]
    E --> G[Identify attachments and inline parts]
    F --> H[Normalise body]
    G --> I[Extract supported attachment text]
    H --> J[Persist body representation]
    I --> K[Persist attachment representations]
    J --> L[Final generation/deletion check]
    K --> L
    L --> M[Commit processing result and outbox event]
    M --> N[content.ready]
```

### 5.2 Temporal workflow boundary

Use a workflow such as `ProcessEmailWorkflow` for one email source generation. The workflow should coordinate durable steps; external operations belong in Activities.

Suggested Activities:

- `load_email_context`
- `fetch_raw_message`
- `parse_mime_message`
- `extract_email_bodies`
- `normalise_email_body`
- `inspect_attachments`
- `extract_attachment_content`
- `persist_extraction_result`
- `verify_resource_generation`

Activities must be idempotent. Workflow code must be deterministic and must not directly access PostgreSQL, SeaweedFS, Stalwart or model services.

Do not pass full MIME messages, attachment binaries or large extracted text through Temporal workflow arguments or history. Pass resource IDs, generation numbers, object references and compact result metadata. Store large intermediate artifacts in the user's data environment.

### 5.3 Batch handling

The upstream event may be emitted per email, but do not create an unbounded number of expensive workflows or activities without limits. Apply worker concurrency limits and batch attachment-extraction work where beneficial.

A single email workflow can orchestrate a small number of attachment activities. Large or complex attachments may be processed by separate activities or child workflows with bounded concurrency.

---

## 6. MIME parsing and body extraction

### 6.1 Parser

Use Python's standard `email` package initially. Keep it behind an adapter so that a different parser can be introduced if real-world compatibility requires it.

The parser must handle:

- `text/plain` and `text/html` parts.
- `multipart/alternative`.
- `multipart/mixed` and nested multiparts.
- Inline resources referenced by Content-ID.
- Attachments with filenames and content-disposition metadata.
- Encoded headers and non-UTF-8 charsets.
- Transfer encodings such as base64 and quoted-printable.
- Nested `message/rfc822` messages.
- Missing or malformed optional headers.
- Parser defects and malformed MIME sections.

Do not assume the declared MIME type or filename is correct. Detect file types from content where practical and safe.

### 6.2 Body selection

Initial selection policy:

1. Extract all available `text/plain` alternatives.
2. Extract all available `text/html` alternatives.
3. Prefer a usable plain-text body for the primary normalised text.
4. If plain text is absent or unusable, convert HTML to readable text.
5. Record which alternative was selected and why.
6. Preserve both originals where present.

Do not concatenate the plain-text and HTML alternatives: they commonly represent the same body and concatenation would duplicate content.

### 6.3 HTML conversion

Use BeautifulSoup or an equivalent HTML parser to convert HTML into readable text.

Initial requirements:

- Remove scripts, styles and non-visible markup.
- Preserve paragraphs and meaningful line breaks.
- Preserve headings and list boundaries in the text representation where possible.
- Preserve meaningful link text and optionally the target URL as structured metadata.
- Handle HTML entities and malformed markup.
- Avoid deleting content merely because it resembles a signature or quoted reply.

Keep the original HTML separately. Normalisation must be deterministic for a given normaliser version.

### 6.4 Quoted history and signatures

For v1, preserve quoted history and signatures. They can contain useful evidence and are difficult to identify reliably across email clients and languages.

Do not remove quoted replies or signatures as part of the initial normalisation pipeline. A later version may add separately identified sections or optional derived views, provided the original content remains available and the transformation is versioned and evaluated.

### 6.5 Headers

The Source Integration Service owns canonical email metadata such as subject, sender, recipients, dates and source identifiers. The MIME parser may extract headers to validate or enrich parsing, but should not silently overwrite authoritative canonical fields.

Record parser diagnostics when MIME headers disagree with the canonical metadata.

---

## 7. Attachment processing

### 7.1 Attachment model

Treat attachments as independent content artifacts linked to their parent email. They may later be linked to document resources from other source systems, but a matching filename or hash must not automatically imply that two resources are the same logical document.

For each attachment, capture:

- Internal attachment/resource ID.
- Parent email resource ID and source generation.
- MIME part path or stable part identifier within the captured message.
- Original filename, if present.
- Declared MIME type.
- Detected MIME type.
- Content disposition (`attachment` or `inline`).
- Content-ID, if present.
- Byte size.
- SHA-256 content hash.
- Object-storage key/reference, if retained.
- Extraction status and diagnostics.
- Extractor name and version.

### 7.2 Initial supported formats

| Format | Initial library | Output |
|---|---|---|
| PDF | PyMuPDF | Page-aware extracted text and page metadata |
| DOCX | python-docx | Paragraph and table text where practical |
| XLSX | openpyxl | Sheet names, cell values and structured text representation |
| HTML | BeautifulSoup | Normalised readable text |
| Plain text | Python standard library | Decoded text |
| Images | Metadata only in v1 | No OCR or image understanding in this milestone |
| Unsupported formats | None | Metadata retained; status `UNSUPPORTED` |

Extraction should preserve useful structure where practical. For example, PDF page boundaries and spreadsheet sheet names should remain available to downstream processing.

### 7.3 Binary storage policy

Stalwart already stores original message and attachment data in its own storage. Avoid copying all binaries into Rosalind by default unless the Source Integration contract, portability requirements or an explicit caching policy requires it.

If Rosalind stores an attachment binary, use a content-addressed key based on SHA-256 and retain the reference and retention policy in PostgreSQL. Do not depend on undocumented internal Stalwart storage paths; use the supported source integration interface.

### 7.4 Attachment safety

Attachments are untrusted input. Enforce:

- Maximum message and attachment sizes.
- Maximum extracted text size.
- MIME and file-signature validation where possible.
- Parser timeouts and memory limits.
- Decompression and archive expansion limits if archive support is added.
- No execution of macros, scripts or embedded active content.
- Isolation of parsers where practical.
- Explicit unsupported or rejected statuses instead of silent omission.

Do not recursively extract archives in v1 unless there is a specific requirement and resource policy.

---

## 8. Normalised content contract

The output must be independent of the source connector and the later retrieval implementation.

A conceptual representation:

```python
class ExtractedContent:
    id: UUID
    resource_id: UUID
    source_generation: int
    content_kind: str
    original_content_hash: str
    extracted_content_hash: str
    raw_text: str | None
    normalised_text: str | None
    original_html: str | None
    parser_name: str
    parser_version: str
    normalisation_profile: str
    normalisation_version: str
    extraction_status: str
    created_at: datetime
```

This is a conceptual contract, not a requirement to store every field in one table. Use typed relational tables for stable, frequently queried attributes and JSONB for parser diagnostics or format-specific metadata where appropriate.

### 8.1 Content kinds

At minimum distinguish:

- `email_body`
- `attachment_text`
- `inline_resource_metadata`
- `nested_email`

Nested email processing policy should be explicit. In v1, identify and preserve nested message parts and their metadata. Full recursive processing can be enabled with bounded depth and resource limits if needed.

### 8.2 Text preservation

Keep these concepts distinct:

- Original body bytes or raw MIME object: preserved in source capture storage.
- Decoded original plain-text body: extracted representation.
- Original HTML body: extracted representation.
- Normalised text: derived output selected for downstream use.

Do not replace an original representation with normalised text.

---

## 9. PostgreSQL persistence

The user's Rosalind PostgreSQL database is the durable store for canonical and derived structured content. The service must not write RAG-specific tables into Stalwart's database.

Suggested logical tables:

| Table | Responsibility |
|---|---|
| `extracted_contents` | Versioned body and attachment text representations |
| `content_extractions` | Processing runs, status, parser and normaliser versions |
| `attachments` | Attachment metadata and provenance |
| `document_artifacts` | Generic extracted document/artifact records reusable by future sources |
| `extraction_errors` | Structured diagnostics and terminal failures |
| `outbox_events` | Durable downstream events, if not already provided by shared infrastructure |

The existing canonical email tables remain owned by the Source Integration / resource domain. Do not create a second authoritative email record in the processing module.

### 9.1 Suggested relationships

```text
Email (canonical resource)
  |
  +-- ContentExtractionRun
  |      |
  |      +-- ExtractedContent (email_body)
  |      |
  |      +-- ExtractionError (zero or more)
  |
  +-- Attachment
         |
         +-- ContentExtractionRun
         |      |
         |      +-- ExtractedContent (attachment_text)
         |      +-- ExtractionError (zero or more)
         |
         +-- DocumentArtifact / object reference
```

### 9.2 Uniqueness and idempotency

Use uniqueness constraints that prevent duplicate outputs for the same resource generation and transformation profile.

For example, the logical identity of an extraction output can be based on:

- Resource ID.
- Source generation.
- Content kind or attachment ID.
- Parser version.
- Normalisation/extraction profile version.

Do not use a filename as an attachment identity. Use a stable part identity within the source generation and content hash as appropriate.

### 9.3 Content hashes

Maintain separate hashes for:

- Original captured message content.
- Individual attachment bytes.
- Extracted/normalised text output.

Hashes support change detection, idempotency, diagnostics and deduplication. They do not prove that two different source resources are the same logical document.

---

## 10. Versioning and reprocessing

Extraction must be independently repeatable without re-fetching the source email when the captured raw message is still available.

Version separately:

- MIME parser.
- Body-selection policy.
- HTML normaliser.
- Attachment extractor by format.
- Text conversion policy.

A processing profile should identify the exact transformation configuration used to create each output.

### 10.1 Reprocessing example

If the HTML normaliser changes:

1. Select the affected content records.
2. Read the preserved raw HTML or raw MIME snapshot.
3. Run the new normaliser version.
4. Persist a new derived representation.
5. Validate output and extraction metrics.
6. Mark the new representation active for downstream consumers.
7. Retain the previous representation until the new one is validated and no longer needed.

The Indexing Service should be notified that a new content version is ready. It should not need to know how the email was originally captured.

### 10.2 Active representation

Define an explicit way to identify the active successful extraction for each resource generation and processing profile. Do not assume that the newest row by timestamp is always the correct active output; failed or incomplete runs must not supersede a previous valid result.

---

## 11. Events and service contracts

### 11.1 Input events

- `source.email.raw_captured`
- `source.email.deleted`
- `source.email.generation_changed` or a new `raw_captured` event for the new generation
- `source.account.disconnected` where account lifecycle affects processing

The exact event names and schemas should be aligned with the Source Integration Service contract.

### 11.2 Output events

At minimum:

- `content.email.ready`
- `content.attachment.ready`
- `content.email.processing_failed` (terminal failure only)
- `content.email.processing_cancelled` where useful operationally
- `content.resource.deleted` or a shared lifecycle event confirming derived content removal

A single `content.ready` event with a `content_kind` and resource references may be preferable to multiple event types. Choose one contract and version it consistently.

### 11.3 Transactional outbox

Persist extraction results and their downstream event in the same PostgreSQL transaction. An outbox relay publishes the event to Temporal or the downstream service.

This avoids a dual-write failure where content is committed but the downstream notification is lost. Consumers must still be idempotent because events may be delivered more than once.

---

## 12. Lifecycle, deletion and stale work

### 12.1 Source deletion

When the source integration layer reports permanent email deletion:

1. The source/resource layer marks the resource deleted or unavailable and increments its generation.
2. Retrieval must immediately exclude the resource based on canonical lifecycle state.
3. The processing workflow is cancelled or invalidated.
4. Extracted body text and attachment-derived text are removed according to the deletion policy.
5. Rosalind-managed cached attachment artifacts are deleted where required.
6. Extraction state is marked deleted/purged.
7. A durable completion event or status is recorded.

The Source Integration Service owns the source deletion event and canonical source status. The Content Processing Service owns removal of its derived content.

### 12.2 Stale-worker protection

Every processing request and persisted result must carry the source generation.

Before committing results, re-check that:

- The resource is not deleted.
- The generation is still the expected generation.
- The captured content hash still corresponds to the expected source version.

A worker processing generation N must not persist active content after generation N+1 has replaced or deleted it.

### 12.3 Trash and mailbox moves

Moving an email to Trash is not necessarily permanent deletion. The Source Integration Service maps source-specific semantics into canonical lifecycle state. Content Processing should not purge content merely because mailbox membership changes.

Archive, read/unread and mailbox moves ordinarily do not require MIME extraction again. They are source metadata changes, not content changes.

### 12.4 Account disconnection

Disconnecting a source account is not automatically equivalent to deleting all previously synchronised content. Retention or purge must follow an explicit user-level policy. The processing service should stop new work and respond to the canonical lifecycle decision made by the source/resource layer.

---

## 13. Failure handling and retries

Classify failures so that transient infrastructure problems do not become permanent content failures.

| Failure | Handling |
|---|---|
| Temporary SeaweedFS/network error | Retry with backoff |
| Temporary PostgreSQL failure | Retry activity; do not acknowledge completion |
| Raw object missing | Retry briefly, then terminal diagnostic if confirmed missing |
| Malformed MIME | Record parser defects; extract recoverable parts where safe |
| Unsupported attachment type | Keep metadata; mark `UNSUPPORTED` |
| Attachment exceeds policy limit | Mark `REJECTED_LIMIT`; continue processing other parts |
| Individual attachment parser failure | Record attachment failure; do not fail the whole email unnecessarily |
| Resource deleted during processing | Cancel or mark stale; do not persist active output |
| Worker crash | Temporal retries/recovery; idempotent activities |
| Database commit succeeds but event delivery fails | Outbox relay retries |

Use bounded retries and dead-letter/terminal failure reporting. Avoid infinite retries for malformed input or unsupported formats.

Suggested status values:

- `PENDING`
- `PROCESSING`
- `COMPLETED`
- `PARTIAL`
- `RETRYABLE_FAILURE`
- `FAILED`
- `UNSUPPORTED`
- `REJECTED_LIMIT`
- `CANCELLED`
- `STALE`
- `DELETED`

An email can complete with a usable body while one attachment is unsupported or failed. Model per-attachment status separately from overall email processing status.

---

## 14. Security and privacy

Email content and attachments are untrusted user-controlled input.

Requirements:

- Run workers with least-privilege access to the user's data environment.
- Resolve tenant/environment context from trusted service configuration.
- Never use a caller-supplied tenant ID as the only isolation control.
- Keep source credentials and database/object-storage credentials out of events and logs.
- Do not log email bodies, attachment content or raw MIME payloads.
- Use TLS for network communication in deployed environments.
- Protect PostgreSQL, SeaweedFS and backups according to the user's data-plane security policy.
- Enforce per-user storage and processing quotas.
- Apply file size, parser time, memory and decompression limits.
- Keep parser libraries patched and scan dependencies/images.
- Consider sandboxed subprocesses or containers for parsers exposed to hostile files.
- Ensure deletion propagates to all derived content and cached objects under the applicable retention policy.

Do not treat extracted text as trusted instructions. This service extracts content; it does not execute content or interpret embedded instructions.

---

## 15. Observability

Provide structured logs and metrics without logging personal content.

### 15.1 Metrics

- Emails processed per minute.
- Processing latency by stage.
- Attachment extraction latency by format.
- MIME parse success and defect rates.
- Attachment extraction success, unsupported and failure rates.
- Retry and terminal failure counts.
- Bytes and attachments processed.
- Worker queue/task backlog.
- Stale-generation and deletion cancellation counts.
- Reprocessing volume by parser/normaliser version.

### 15.2 Tracing and logs

Include:

- Workflow ID and Activity ID.
- Tenant/environment identifier where safe.
- Resource ID.
- Source generation.
- Processing profile/version.
- Attachment ID where relevant.
- Error category and retry count.

Avoid including subject lines, email addresses, bodies, filenames if they may expose sensitive information, raw object keys containing personal identifiers, or attachment data in ordinary logs.

---

## 16. Testing strategy

### 16.1 MIME fixtures

Build a curated corpus containing:

- Plain-text email.
- HTML-only email.
- Multipart alternative email.
- Multipart mixed email with attachments.
- Inline images and Content-ID references.
- Non-UTF-8 and encoded headers.
- Quoted-printable and base64 transfer encodings.
- Nested email (`message/rfc822`).
- Long quoted conversations.
- Signatures in different languages and formats.
- Missing or malformed headers.
- Malformed MIME boundaries and parser defects.
- Empty body and attachment-only messages.

### 16.2 Attachment fixtures

Include:

- Text PDF and scanned/image-only PDF.
- DOCX with paragraphs and tables.
- XLSX with multiple sheets, formulas and unusual cell content.
- HTML and plain-text files.
- Incorrect MIME type or misleading file extension.
- Corrupt files.
- Very large files.
- Unsupported formats.

OCR for scanned PDFs and images is out of scope initially; the system should report that no usable text was extracted rather than inventing text.

### 16.3 Reliability tests

- Duplicate `raw_captured` event.
- Worker crash during each processing stage.
- Object storage temporarily unavailable.
- PostgreSQL unavailable during persistence.
- Outbox event delivery delayed.
- Email updated while older generation is processing.
- Email permanently deleted while processing.
- Attachment extraction fails while body extraction succeeds.
- Reprocessing with a new parser version.
- Retry after partial completion.
- Two workers attempt the same resource generation concurrently.

### 16.4 Quality assertions

Test extraction correctness, not just that a parser returns a string. Use expected outputs for representative fixtures and track regressions between parser versions.

---

## 17. Implementation milestones

### Milestone 1 — Contracts and persistence

- [ ] Agree the `source.email.raw_captured` event contract with Source Integration.
- [ ] Define resource generation and content-hash semantics.
- [ ] Define extraction and attachment domain models.
- [ ] Create PostgreSQL migrations.
- [ ] Define SeaweedFS read/write adapter contracts.
- [ ] Define statuses, error categories and processing profile versions.

**Deliverable:** the service can load a captured email context and persist an extraction-run record.

### Milestone 2 — MIME parsing and email body extraction

- [ ] Implement raw `.eml` loading.
- [ ] Parse MIME structure.
- [ ] Extract plain-text and HTML alternatives.
- [ ] Implement deterministic HTML-to-text conversion.
- [ ] Preserve originals and record selected body strategy.
- [ ] Add fixtures and parser diagnostics.

**Deliverable:** a raw email can be parsed and its body representations persisted in PostgreSQL.

### Milestone 3 — Attachment inspection and extraction

- [ ] Identify attachment and inline MIME parts.
- [ ] Compute SHA-256 hashes and sizes.
- [ ] Implement PDF extraction with PyMuPDF.
- [ ] Implement DOCX extraction with python-docx.
- [ ] Implement XLSX extraction with openpyxl.
- [ ] Persist attachment metadata and extracted text.
- [ ] Implement limits and unsupported-format status.

**Deliverable:** supported attachments produce structured, provenance-preserving text artifacts.

### Milestone 4 — Temporal integration and lifecycle correctness

- [ ] Implement `ProcessEmailWorkflow`.
- [ ] Implement idempotent Activities.
- [ ] Add bounded retries and concurrency limits.
- [ ] Add stale-generation checks before persistence.
- [ ] Implement deletion cancellation and derived-content purge.
- [ ] Persist completion event through transactional outbox.

**Deliverable:** processing survives retries and restarts, and stale/deleted content cannot be reactivated.

### Milestone 5 — Reprocessing and operational readiness

- [ ] Add parser/normaliser profile versioning.
- [ ] Implement controlled reprocessing.
- [ ] Add structured logs, metrics and tracing.
- [ ] Add load tests and resource-limit tests.
- [ ] Validate backup and restore of extracted content and referenced artifacts.
- [ ] Document operational procedures for failed and stuck workflows.

**Deliverable:** the service is operationally supportable and can regenerate content from captured source data.

---

## 18. Acceptance criteria

The Content Processing Service is ready for the next milestone when:

1. A `source.email.raw_captured` event starts processing for the correct user's environment.
2. The service loads the raw message through its supported object-storage reference.
3. Representative MIME messages are parsed correctly, including multipart and encoded content.
4. Original body alternatives are preserved and normalised text is persisted separately.
5. Supported PDF, DOCX and XLSX attachments produce extracted text with provenance and version metadata.
6. Unsupported and malformed content is reported explicitly without silently disappearing.
7. Reprocessing the same source generation and profile is idempotent.
8. A new parser/normaliser version can produce a new representation without refetching the source message.
9. A stale worker cannot persist active content for a superseded or deleted generation.
10. Source deletion removes or invalidates derived content according to the lifecycle policy.
11. Content persistence and downstream notification use a reliable outbox mechanism.
12. No embedding model, vector database, search engine or LLM is required to run the service.
13. All data remains inside the correct user's independently controlled Rosalind environment.

---

## 19. Handoff to the Indexing Service

When processing completes, the Content Processing Service exposes stable content records and emits a versioned event indicating which content representations are ready.

The Indexing Service should receive references and versions, not large text payloads in the event.

Suggested downstream information:

- User/environment reference.
- Canonical resource ID and resource type.
- Source generation.
- Extracted content ID(s).
- Content kind (`email_body` or `attachment_text`).
- Extracted content hash.
- Extraction profile/version.
- Completion timestamp.

The Indexing Service can then load the current active extracted content, create resource-specific chunks, generate embeddings and update PostgreSQL full-text and pgvector indexes.

The Content Processing Service must not know the chunking strategy, embedding model, vector dimensions or retrieval index schema.

---

## 20. Technical references

- [Python `email` package documentation](https://docs.python.org/3/library/email.html)
- [Beautiful Soup documentation](https://www.crummy.com/software/BeautifulSoup/bs4/doc/)
- [PyMuPDF documentation](https://pymupdf.readthedocs.io/)
- [python-docx documentation](https://python-docx.readthedocs.io/)
- [openpyxl documentation](https://openpyxl.readthedocs.io/)
- [Temporal Python SDK documentation](https://docs.temporal.io/develop/python)
- [RFC 5322 — Internet Message Format](https://www.rfc-editor.org/rfc/rfc5322)
- [RFC 2045 — MIME Part One](https://www.rfc-editor.org/rfc/rfc2045)
- [RFC 2046 — MIME Part Two](https://www.rfc-editor.org/rfc/rfc2046)

---

## 21. Definition of done

The milestone is complete when Rosalind can take a captured raw email, parse its MIME structure, extract and normalise its body, identify and extract text from supported attachments, persist all derived representations with provenance and version information, and reliably notify the Indexing Service that the content is ready.

The result is a source-independent content layer. It prepares email data for retrieval without coupling extraction to chunking, embeddings, vector storage or an LLM.
