# Rosalind EnronQA retrieval evaluation

A standalone black-box evaluator for Rosalind's email retrieval. It prepares
EnronQA queries, reconstructs or seeds messages into isolated Stalwart
mailboxes, triggers normal Rosalind ingestion through existing control-plane
APIs, resolves resource IDs through a read-only diagnostic query, runs queries
through MCP `search_emails`, and scores the target email.

It does not import Rosalind modules, implement retrieval, or query message
content. Real EnronQA input, identifier state, and generated artefacts are
private and must not be committed.

## Setup

```bash
cd evaluation
uv sync
```

## One-command evaluation

Copy `config/evaluate.example.toml` to `config/evaluate.toml`. One file
contains shared endpoints, isolated account definitions, and named plans.
Credentials stay in the environment variables named by each account. Replace
the smoke plan's query ID with a real query for that mailbox, then run:

```bash
uv run rag-eval evaluate \
  --config config/evaluate.toml \
  --plan smoke \
  --dataset datasets/prepared/enronqa \
  --run-dir runs/smoke-phanis-s-1
```

The command:

1. Resolves the pinned plan to exactly one query and one known target email.
2. Materialises a deterministic RFC 5322 message from EnronQA, or reuses a
   verified cached copy. Pass `--force-materialize` to regenerate it.
3. Checks shared services. In explicit `runtime.mode = "local"`, it may invoke
   the repository's existing `just up` recipe and wait for readiness.
4. Provisions or confirms the account's isolated mail environment through the
   existing control-plane API.
5. Imports the one selected message through the shared JMAP gateway.
6. Calls the existing control-plane ingestion and sync endpoints.
7. Polls a read-only diagnostic query until the seeded message is ready.
8. Runs only the selected query through MCP.
9. Scores and writes the report plus a private progress/audit event log.

Reconstructed messages are marked with provenance headers. They exercise the
real ingestion path, but they are not original Enron MIME messages.

Build cached messages for the whole dataset when needed:

```bash
uv run rag-eval materialize-messages \
  --config config/evaluate.toml \
  --dataset datasets/prepared/enronqa \
  --all
```

The cache lives at `[messages].directory` and is ignored by Git. Metadata and
file hashes are checked on reuse; corrupt entries are regenerated atomically.
If a regenerated message differs from one already seeded for that document,
seeding stops with a corpus-mismatch error instead of adding a second version
to the mailbox.

Progress is printed as stages run. Structured events are written to
`<run-dir>/events.jsonl`; use `--quiet` for failures/final output only and
`--verbose` for additional details. Tokens, database URLs, query text, and
message content are never written to the event log.

It stops before retrieval when seeding fails, ingestion preparation fails, a
message has a terminal ingestion state, or the readiness timeout expires. A
partially written run directory is never reused.

The diagnostic database role must be read-only. Its query selects identifiers
and processing states only, never subjects, bodies, senders, recipients, or
attachment text.

## Individual stages

Preparation reads the imported dataset without modifying it:

```bash
uv run rag-eval prepare-enronqa \
  --input datasets/raw/enronqa \
  --output datasets/prepared/enronqa \
  --splits dev,test
```

`documents.jsonl` deduplicates emails repeated across splits;
`queries.jsonl` and `qrels.tsv` retain split and target associations. Answers
and rationales are not copied. Train is excluded by default.

Match against original messages:

```bash
uv run rag-eval match-sources \
  --dataset datasets/prepared/enronqa \
  --raw-corpus /private/path/to/enron/maildir
```

This writes immutable match evidence to `source-mapping.csv`. Mutable IDs live
separately in `identifiers.csv` and survive rematching.

Seed one EnronQA user into its isolated Stalwart account:

```bash
uv run rag-eval seed \
  --mapping datasets/prepared/enronqa/source-mapping.csv \
  --state datasets/prepared/enronqa/identifiers.csv \
  --raw-corpus /private/path/to/enron/maildir \
  --account phanis-s \
  --config config/evaluate.toml \
  --dry-run
```

Remove `--dry-run` to import. Messages use JMAP blob upload and
`Email/import`, never SMTP. A stable mailbox keyword makes retries idempotent.

If ingestion is started separately, resource IDs can be merged from a private
CSV containing `document_id` or `stalwart_email_id` and `resource_id`:

```bash
uv run rag-eval attach-resources \
  --state datasets/prepared/enronqa/identifiers.csv \
  --resources /private/path/to/resource-ids.csv
```

Run and score separately when ingestion is managed outside `evaluate`:

```bash
uv run rag-eval run \
  --config config/evaluate.toml \
  --queries datasets/prepared/enronqa/queries.jsonl \
  --state datasets/prepared/enronqa/identifiers.csv \
  --account phanis-s \
  --split dev \
  --run-dir runs/dev-phanis-s-hybrid

uv run rag-eval score \
  --run runs/dev-phanis-s-hybrid \
  --qrels datasets/prepared/enronqa/qrels.tsv \
  --queries datasets/prepared/enronqa/queries.jsonl
```

## Output and metrics

A run directory contains requested parameters, tool schemas, raw requests and
responses, a TREC run, errors, metrics, and `report.md`. Responses contain real
snippets and are sensitive.

Scoring collapses chunk results to unique parent emails before ranking. It
reports target rank, Hit@1, Hit@5, Hit@10, MRR, and original/rephrased groups.
EnronQA identifies one known-positive target per query but does not establish
that every other email is irrelevant, so these are not reported as Precision,
Recall, or nDCG.

## Tests

```bash
uv run pytest
uv run ruff check src tests
uv run mypy src/rag_eval
```
