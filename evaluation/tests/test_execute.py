from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from rag_eval.io import iter_jsonl, write_jsonl
from rag_eval.runs.execute import RunSettings, execute_run
from rag_eval.state import write_identifiers


class FakeConnection:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def list_tools(self) -> list[dict[str, Any]]:
        return [{"name": "search_emails", "input_schema": {}}]

    async def search_emails(self, arguments: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(arguments)
        if arguments["query"] == "first" and not arguments.get("cursor"):
            return {
                "mode_effective": "hybrid",
                "next_cursor": "page-2",
                "results": [
                    {"resource_id": "r1", "score": 0.9},
                    {"resource_id": "r1", "score": 0.8},
                    {"resource_id": "r2", "score": 0.7},
                ],
            }
        if arguments["query"] == "first":
            return {
                "mode_effective": "hybrid",
                "next_cursor": None,
                "results": [{"resource_id": "r3", "score": 0.6}],
            }
        return {
            "mode_effective": "lexical",
            "next_cursor": None,
            "results": [{"resource_id": "unknown", "score": 0.1}],
        }


def test_run_pages_and_collapses_chunks_to_unique_emails(tmp_path: Path) -> None:
    state = tmp_path / "identifiers.csv"
    write_identifiers(
        state,
        {
            f"d{index}": {
                "document_id": f"d{index}",
                "stalwart_email_id": f"s{index}",
                "resource_id": resource,
                "seed_status": "imported",
                "seed_error": "",
                "ingestion_state": "ready",
                "ingestion_error": "",
            }
            for index, resource in enumerate(("r1", "r2", "r3"), start=1)
        },
    )

    queries = tmp_path / "queries.jsonl"
    write_jsonl(
        queries,
        [
            {
                "query_id": "q1",
                "query": "first",
                "target_document_id": "d1",
                "split": "dev",
                "question_type": "question",
            },
            {
                "query_id": "q2",
                "query": "second",
                "target_document_id": "d2",
                "split": "dev",
                "question_type": "question",
            },
            {
                "query_id": "q3",
                "query": "missing",
                "target_document_id": "missing",
                "split": "dev",
                "question_type": "question",
            },
        ],
    )
    run_dir = tmp_path / "run"
    connection = FakeConnection()
    result = asyncio.run(
        execute_run(
            connection,
            queries_path=queries,
            state_path=state,
            run_dir=run_dir,
            settings=RunSettings(depth=3, max_pages=3),
            metadata={"application_revision": "abc"},
        )
    )
    assert result.queries_executed == 2
    assert result.unavailable_targets == 1
    assert len(connection.calls) == 3

    trec = [line.split() for line in (run_dir / "run.trec").read_text().splitlines()]
    assert [(row[0], row[2], row[3]) for row in trec] == [
        ("q1", "d1", "1"),
        ("q1", "d2", "2"),
        ("q1", "d3", "3"),
        ("q2", trec[3][2], "1"),
    ]
    assert trec[3][2].startswith("x_")
    manifest = json.loads((run_dir / "run.json").read_text())
    assert manifest["application_revision"] == "abc"
    assert manifest["effective_mode_counts"] == {"hybrid": 2, "lexical": 1}
    errors = list(iter_jsonl(run_dir / "errors.jsonl"))
    assert errors[0]["error_type"] == "unavailable_target"
