# Rosalind EnronQA retrieval evaluation

A standalone black-box evaluator for Rosalind's email retrieval. It prepares
EnronQA queries, seeds matched original messages into isolated Stalwart
mailboxes, runs queries through the public MCP `search_emails` tool, and scores
the returned email containing the EnronQA target.

It does not import Rosalind modules, query the Rosalind database, or implement
retrieval. Real EnronQA input and generated artefacts are private and must not
be committed.

## Setup

```bash
cd evaluation
uv sync
```

## Prepare EnronQA

The imported dataset lives at `evaluation/datasets/raw/enronqa/`. Preparation
reads it without modifying it:

```bash
uv run rag-eval prepare-enronqa \
  --input datasets/raw/enronqa \
  --output datasets/prepared/enronqa \
  --splits dev,test
```

This writes:

```text
datasets/prepared/enronqa/
  manifest.json
  documents.jsonl
  queries.jsonl
  qrels.tsv
  preparation-report.json
```

The same email appearing in `dev` and `test` is stored once. Queries retain
their split and target document. Answers and rationales are not copied. Train
is excluded by default.

## Match original messages

EnronQA's `email` field is cleaned text, not an original RFC 5322 message. To
run the real ingestion path, provide the raw Enron archive:

```bash
uv run rag-eval match-sources \
  --dataset datasets/prepared/enronqa \
  --raw-corpus /private/path/to/enron/maildir \
  --output datasets/prepared/enronqa/source-mapping.csv
```

Matching uses the EnronQA mailbox path, then checks token overlap against the
original message. A document is `matched` only when the candidate is unique and
passes the overlap threshold. Missing, ambiguous, and content-mismatched
records are recorded rather than replaced with synthetic messages.

The mapping is also the private state file for seeding and ingestion. Do not
commit it.

## Seed Stalwart

Copy `config/stalwart.example.toml` and set its environment variables in your
shell. The target must be an isolated test instance with outbound delivery
disabled. Do not point this at production.

```bash
uv run rag-eval seed \
  --mapping datasets/prepared/enronqa/source-mapping.csv \
  --raw-corpus /private/path/to/enron/maildir \
  --source-user phanis-s \
  --config config/stalwart.toml \
  --dry-run
```

Remove `--dry-run` to import. One EnronQA user maps to one isolated Stalwart
account/mailbox, so `--source-user` is required. Seed multiple users by using
separate test accounts and mailboxes, not by putting them in one mailbox.

Messages are imported with JMAP blob upload and `Email/import`, never SMTP.
Each imported email carries a stable `rosalind-seed-…` keyword. A resumed run
queries for that keyword before uploading, so a lost response does not create a
duplicate. The returned Stalwart email ID is saved in the mapping after every
batch.

## Ingest and attach resource IDs

Run Rosalind's normal ingestion for the mailbox. After ingestion, obtain the
source-to-Rosalind IDs from read-only ingestion diagnostics and write a private
CSV with `document_id` or `stalwart_email_id` and `resource_id` columns:

```csv
document_id,resource_id
d_...,...
```

Merge it into the mapping:

```bash
uv run rag-eval attach-resources \
  --mapping datasets/prepared/enronqa/source-mapping.csv \
  --resources /private/path/to/resource-ids.csv
```

The benchmark runner uses only these mapped IDs; it never reads the database.
Queries whose target has no `resource_id` are recorded as unavailable rather
than retrieval misses.

## Run and score

Copy `config/mcp.example.toml`, set the MCP URL and token environment variable,
and use a token for the test account containing the selected EnronQA mailbox.

```bash
uv run rag-eval run \
  --config config/mcp.toml \
  --queries datasets/prepared/enronqa/queries.jsonl \
  --mapping datasets/prepared/enronqa/source-mapping.csv \
  --mailbox phanis-s \
  --split dev \
  --mode hybrid \
  --run-dir runs/dev-phanis-s-hybrid
```

Then score offline:

```bash
uv run rag-eval score \
  --run runs/dev-phanis-s-hybrid \
  --qrels datasets/prepared/enronqa/qrels.tsv \
  --queries datasets/prepared/enronqa/queries.jsonl
```

A run directory contains the requested parameters, tool schemas, raw requests
and responses, a TREC run, errors, metrics, and `report.md`. Responses contain
real snippets and are sensitive; keep `runs/` private.

Scoring collapses chunk results to unique parent emails before ranking. It
reports target rank, Hit@1, Hit@5, Hit@10, and MRR. EnronQA labels one known
positive per query but does not establish that all other emails are irrelevant,
so the report deliberately does not call these metrics Precision, Recall, or
nDCG. Queries are averaged individually; per-mailbox and original/rephrased
groups are reported separately.

## Tests

```bash
uv run pytest
uv run ruff check src tests
uv run mypy src/rag_eval
```
