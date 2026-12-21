"""Attach Rosalind resource IDs obtained from ingestion diagnostics."""

from __future__ import annotations

import csv
from pathlib import Path

from rag_eval.state import (
    empty_identifier,
    read_identifiers,
    write_identifiers,
)


def attach_resources(state_path: Path, resources_path: Path) -> int:
    """Merge resource IDs keyed by document_id or stalwart_email_id."""

    with resources_path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = set(reader.fieldnames or [])
        if not {"document_id", "stalwart_email_id"} & fieldnames:
            raise ValueError(
                "resources CSV needs a document_id or stalwart_email_id column"
            )
        if "resource_id" not in fieldnames:
            raise ValueError("resources CSV must have a resource_id column")
        by_document: dict[str, str] = {}
        by_stalwart: dict[str, str] = {}
        for row in reader:
            resource_id = row.get("resource_id", "").strip()
            if not resource_id:
                continue
            document_id = row.get("document_id", "").strip()
            stalwart_id = row.get("stalwart_email_id", "").strip()
            if document_id:
                by_document[document_id] = resource_id
            if stalwart_id:
                by_stalwart[stalwart_id] = resource_id

    identifiers = read_identifiers(state_path)
    updated = 0
    for document_id, resource_id in by_document.items():
        row = identifiers.setdefault(document_id, empty_identifier(document_id))
        row["resource_id"] = resource_id
        updated += 1
    for row in identifiers.values():
        stalwart_id = row.get("stalwart_email_id", "")
        resource_id = by_stalwart.get(stalwart_id)
        if resource_id and row.get("resource_id") != resource_id:
            row["resource_id"] = resource_id
            updated += 1
    write_identifiers(state_path, identifiers)
    return updated
