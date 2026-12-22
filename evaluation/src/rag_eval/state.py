"""Private mutable identifiers, kept separate from immutable source matches."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from rag_eval.io import atomic_write

IDENTIFIER_COLUMNS = [
    "document_id",
    "stalwart_email_id",
    "resource_id",
    "seed_status",
    "seed_error",
    "message_source",
    "converter_version",
    "source_sha256",
    "generated_sha256",
    "ingestion_state",
    "ingestion_error",
]


def empty_identifier(document_id: str) -> dict[str, str]:
    row = {column: "" for column in IDENTIFIER_COLUMNS}
    row["document_id"] = document_id
    return row


def read_identifiers(path: Path) -> dict[str, dict[str, str]]:
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return {
            row["document_id"]: {
                column: row.get(column, "") for column in IDENTIFIER_COLUMNS
            }
            for row in reader
            if row.get("document_id")
        }


def write_identifiers(path: Path, identifiers: dict[str, dict[str, str]]) -> None:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=IDENTIFIER_COLUMNS)
    writer.writeheader()
    for document_id in sorted(identifiers):
        writer.writerow(
            {
                column: identifiers[document_id].get(column, "")
                for column in IDENTIFIER_COLUMNS
            }
        )
    atomic_write(path, buffer.getvalue().encode("utf-8"))
