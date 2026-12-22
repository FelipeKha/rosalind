"""Idempotent import of matched original messages into a Stalwart mailbox."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from rag_eval.corpus.match import read_mapping
from rag_eval.io import stable_id
from rag_eval.messages import MESSAGE_SOURCE, MaterializedMessage
from rag_eval.seeding.jmap import JmapClient, JmapError
from rag_eval.state import (
    empty_identifier,
    read_identifiers,
    write_identifiers,
)


@dataclass(frozen=True, slots=True)
class SeedResult:
    imported: int
    existing: int
    would_import: int
    skipped: int
    failed: int


def seed_keyword(document_id: str) -> str:
    return stable_id("rosalind-seed-", document_id)


def materialized_keyword(message: MaterializedMessage) -> str:
    return stable_id(
        "rosalind-seed-",
        message.document_id,
        message.converter_version,
        message.generated_sha256,
    )


def seed_materialized(
    messages: list[MaterializedMessage],
    state_path: Path,
    client: JmapClient,
    *,
    batch_size: int = 100,
    delay_seconds: float = 0.0,
) -> SeedResult:
    """Seed generated messages without ever replacing a different seeded version."""

    identifiers = read_identifiers(state_path)
    mailbox_id = client.mailbox_id()
    counts = {
        "imported": 0,
        "existing": 0,
        "would_import": 0,
        "skipped": 0,
        "failed": 0,
    }
    processed = 0
    for message in messages:
        row = identifiers.setdefault(
            message.document_id, empty_identifier(message.document_id)
        )
        if row.get("stalwart_email_id"):
            same_identity = (
                row.get("generated_sha256") == message.generated_sha256
                and row.get("converter_version") == message.converter_version
                and row.get("source_sha256") == message.source_sha256
            )
            if same_identity:
                counts["skipped"] += 1
            else:
                counts["failed"] += 1
                row["seed_status"] = "failed"
                row["seed_error"] = "corpus mismatch: seeded message differs"
            continue

        keyword = materialized_keyword(message)
        try:
            existing = client.find_by_keyword(mailbox_id, keyword)
            if existing:
                email_id = existing
                counts["existing"] += 1
                row["seed_status"] = "existing"
            else:
                email_id = client.import_message(
                    mailbox_id, keyword, message.path.read_bytes()
                )
                counts["imported"] += 1
                row["seed_status"] = "imported"
            row["stalwart_email_id"] = email_id
            row["seed_error"] = ""
            row["message_source"] = MESSAGE_SOURCE
            row["converter_version"] = message.converter_version
            row["source_sha256"] = message.source_sha256
            row["generated_sha256"] = message.generated_sha256
        except (OSError, ValueError, JmapError) as exc:
            counts["failed"] += 1
            row["seed_status"] = "failed"
            row["seed_error"] = f"{type(exc).__name__}: {exc}"[:300]

        processed += 1
        if batch_size > 0 and processed % batch_size == 0:
            write_identifiers(state_path, identifiers)
        if delay_seconds > 0 and row.get("seed_status") == "imported":
            time.sleep(delay_seconds)

    write_identifiers(state_path, identifiers)
    return SeedResult(**counts)


def _safe_source(raw_corpus: Path, raw_path: str) -> Path:
    root = raw_corpus.resolve()
    candidate = (raw_corpus / raw_path).resolve()
    if not candidate.is_relative_to(root):
        raise ValueError("mapped source path escapes the raw corpus root")
    return candidate


def seed_stalwart(
    mapping_path: Path,
    state_path: Path,
    raw_corpus: Path,
    client: JmapClient,
    *,
    source_user: str,
    document_ids: set[str] | None = None,
    dry_run: bool = False,
    batch_size: int = 100,
    delay_seconds: float = 0.0,
) -> SeedResult:
    mapping_rows = read_mapping(mapping_path)
    identifiers = read_identifiers(state_path)
    mailbox_id = client.mailbox_id()
    counts = {
        "imported": 0,
        "existing": 0,
        "would_import": 0,
        "skipped": 0,
        "failed": 0,
    }
    processed = 0

    for mapping in mapping_rows:
        if mapping.get("user") != source_user:
            continue
        if mapping.get("match_status") != "matched":
            continue
        document_id = mapping["document_id"]
        if document_ids is not None and document_id not in document_ids:
            continue
        row = identifiers.setdefault(document_id, empty_identifier(document_id))
        if row.get("stalwart_email_id"):
            counts["skipped"] += 1
            continue

        keyword = seed_keyword(document_id)
        try:
            existing = client.find_by_keyword(mailbox_id, keyword)
            if existing:
                counts["existing"] += 1
                if not dry_run:
                    row["stalwart_email_id"] = existing
                    row["seed_status"] = "existing"
                    row["seed_error"] = ""
            elif dry_run:
                counts["would_import"] += 1
                row["seed_status"] = "would_import"
            else:
                source = _safe_source(raw_corpus, mapping["raw_path"])
                email_id = client.import_message(
                    mailbox_id, keyword, source.read_bytes()
                )
                counts["imported"] += 1
                row["stalwart_email_id"] = email_id
                row["seed_status"] = "imported"
                row["seed_error"] = ""
        except (OSError, ValueError, JmapError) as exc:
            counts["failed"] += 1
            row["seed_status"] = "failed"
            row["seed_error"] = f"{type(exc).__name__}: {exc}"[:300]

        processed += 1
        if not dry_run and batch_size > 0 and processed % batch_size == 0:
            write_identifiers(state_path, identifiers)
        if delay_seconds > 0 and not dry_run and row.get("seed_status") == "imported":
            time.sleep(delay_seconds)

    if not dry_run:
        write_identifiers(state_path, identifiers)

    return SeedResult(**counts)
