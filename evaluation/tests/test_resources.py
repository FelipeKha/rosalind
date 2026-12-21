from __future__ import annotations

from pathlib import Path

from rag_eval.corpus.match import MATCH_COLUMNS, read_mapping, write_mapping
from rag_eval.corpus.resources import attach_resources


def test_attaches_resources_by_document_or_stalwart_id(tmp_path: Path) -> None:
    mapping = tmp_path / "mapping.csv"
    rows = []
    for index in (1, 2):
        row = {column: "" for column in MATCH_COLUMNS}
        row.update(
            document_id=f"d{index}",
            match_status="matched",
            stalwart_email_id=f"s{index}",
        )
        rows.append(row)
    write_mapping(mapping, rows)
    resources = tmp_path / "resources.csv"
    resources.write_text(
        "document_id,stalwart_email_id,resource_id\nd1,,resource-1\n,s2,resource-2\n",
        encoding="utf-8",
    )
    assert attach_resources(mapping, resources) == 2
    updated = read_mapping(mapping)
    assert [row["resource_id"] for row in updated] == ["resource-1", "resource-2"]
