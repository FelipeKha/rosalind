"""Attach Rosalind resource IDs obtained from ingestion diagnostics."""

from __future__ import annotations

import csv
from pathlib import Path

from rag_eval.corpus.match import read_mapping, write_mapping


def attach_resources(mapping_path: Path, resources_path: Path) -> int:
    """Merge a CSV keyed by document_id or stalwart_email_id into the mapping."""

    with resources_path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or "resource_id" not in reader.fieldnames:
            raise ValueError("resources CSV must have a resource_id column")
        if not ({"document_id", "stalwart_email_id"} & set(reader.fieldnames)):
            raise ValueError(
                "resources CSV needs a document_id or stalwart_email_id column"
            )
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

    rows = read_mapping(mapping_path)
    updated = 0
    for row in rows:
        resource_id = by_document.get(row["document_id"]) or by_stalwart.get(
            row.get("stalwart_email_id", "")
        )
        if resource_id and row.get("resource_id") != resource_id:
            row["resource_id"] = resource_id
            updated += 1
    write_mapping(mapping_path, rows)
    return updated
