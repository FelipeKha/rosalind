from __future__ import annotations

from pathlib import Path

from rag_eval.corpus.resources import attach_resources
from rag_eval.state import read_identifiers, write_identifiers


def test_attaches_resources_by_document_or_stalwart_id(tmp_path: Path) -> None:
    state = tmp_path / "identifiers.csv"
    write_identifiers(
        state,
        {
            "d1": {
                "document_id": "d1",
                "stalwart_email_id": "s1",
                "resource_id": "",
                "seed_status": "imported",
                "seed_error": "",
                "ingestion_state": "",
                "ingestion_error": "",
            },
            "d2": {
                "document_id": "d2",
                "stalwart_email_id": "s2",
                "resource_id": "",
                "seed_status": "imported",
                "seed_error": "",
                "ingestion_state": "",
                "ingestion_error": "",
            },
        },
    )
    resources = tmp_path / "resources.csv"
    resources.write_text(
        "document_id,stalwart_email_id,resource_id\nd1,,resource-1\n,s2,resource-2\n",
        encoding="utf-8",
    )
    assert attach_resources(state, resources) == 2
    updated = read_identifiers(state)
    assert [updated["d1"]["resource_id"], updated["d2"]["resource_id"]] == [
        "resource-1",
        "resource-2",
    ]
