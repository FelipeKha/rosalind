from __future__ import annotations

from pathlib import Path

import pytest

from rag_eval.corpus.match import MATCH_COLUMNS, write_mapping
from rag_eval.io import write_json, write_jsonl
from rag_eval.plan import RunPlan, load_plan, resolve_plan


def _prepare_plan_inputs(tmp_path: Path) -> Path:
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    write_jsonl(
        dataset / "queries.jsonl",
        [
            {
                "query_id": "q1",
                "query": "What happened?",
                "split": "dev",
                "source_user": "alice",
                "target_document_id": "d1",
            }
        ],
    )
    rows = []
    for document_id, status in (("d1", "matched"), ("d2", "unmatched")):
        row = {column: "" for column in MATCH_COLUMNS}
        row.update(
            document_id=document_id,
            user="alice",
            match_status=status,
            raw_path="maildir/alice/inbox/1." if status == "matched" else "",
            source_sha256="sha",
        )
        rows.append(row)
    write_mapping(dataset / "source-mapping.csv", rows)
    write_jsonl(
        dataset / "documents.jsonl",
        [
            {
                "document_id": "d1",
                "mailbox": "alice",
                "source_path": "alice/inbox/1.",
                "content_sha256": "content-sha",
                "email": "Subject: Test\nAlice evidence.",
            },
            {
                "document_id": "d2",
                "mailbox": "alice",
                "source_path": "alice/inbox/2.",
                "content_sha256": "other-sha",
                "email": "Subject: Other\nEvidence.",
            },
        ],
    )
    write_json(dataset / "manifest.json", {"version": 1})
    return dataset


def test_plan_pins_one_query_and_its_target(tmp_path: Path) -> None:
    dataset = _prepare_plan_inputs(tmp_path)
    plan_file = tmp_path / "plan.toml"
    plan_file.write_text(
        'id = "smoke"\nsplit = "dev"\naccount = "alice"\n'
        'query_ids = ["q1"]\nemails = 1\n',
        encoding="utf-8",
    )
    plan = load_plan(plan_file)
    assert plan == RunPlan("smoke", "dev", "alice", ("q1",), 1)
    resolved = resolve_plan(plan, dataset_dir=dataset)
    assert resolved.target_document_id == "d1"
    assert resolved.message_source == "reconstructed-enronqa"
    assert resolved.target_source_sha256 == "content-sha"


def test_plan_rejects_unmatched_target(tmp_path: Path) -> None:
    dataset = _prepare_plan_inputs(tmp_path)
    write_jsonl(
        dataset / "queries.jsonl",
        [
            {
                "query_id": "q2",
                "query": "Missing?",
                "split": "dev",
                "source_user": "alice",
                "target_document_id": "d2",
            }
        ],
    )
    plan = RunPlan("smoke", "dev", "alice", ("q2",), 1, source="original-enron")
    with pytest.raises(ValueError, match="no matched original"):
        resolve_plan(plan, dataset_dir=dataset)
