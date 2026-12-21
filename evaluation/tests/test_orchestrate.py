from __future__ import annotations

import json
from pathlib import Path

import pytest

from rag_eval.corpus.match import MATCH_COLUMNS, write_mapping
from rag_eval.diagnostics import MessageState
from rag_eval.io import write_jsonl
from rag_eval.orchestrate import (
    IngestionError,
    PipelineSettings,
    execute_pipeline,
)
from rag_eval.runs.execute import RunResult
from rag_eval.seeding.seed import SeedResult
from rag_eval.state import read_identifiers, write_identifiers


class FakeControlPlane:
    def start_ingestion(self) -> dict[str, object]:
        return {"status": "started"}

    def ingestion_status(self) -> dict[str, object]:
        return {"preparation_status": "completed", "sync_status": "not_started"}

    def start_sync(self) -> dict[str, object]:
        return {"status": "started"}

    def sync_now(self) -> dict[str, object]:
        return {"signal": "sync_now"}

    def sync_status(self) -> dict[str, object]:
        return {"status": "running"}


class FakeDiagnostic:
    def __init__(self, state: str) -> None:
        self.state = state

    def lookup(self, source_email_ids: list[str]) -> dict[str, MessageState]:
        return {
            source_id: MessageState(
                source_email_id=source_id,
                resource_id="resource-1" if self.state == "ready" else None,
                state=self.state,  # type: ignore[arg-type]
                error="extraction failed" if self.state == "failed" else None,
            )
            for source_id in source_email_ids
        }


def _fixtures(tmp_path: Path) -> tuple[Path, Path, Path, Path, Path]:
    mapping = tmp_path / "mapping.csv"
    row = {column: "" for column in MATCH_COLUMNS}
    row.update(
        document_id="d1",
        user="alice",
        match_status="matched",
        raw_path="maildir/alice/inbox/1.",
    )
    write_mapping(mapping, [row])
    state = tmp_path / "identifiers.csv"
    write_identifiers(
        state,
        {
            "d1": {
                "document_id": "d1",
                "stalwart_email_id": "",
                "resource_id": "",
                "seed_status": "",
                "seed_error": "",
                "ingestion_state": "",
                "ingestion_error": "",
            }
        },
    )
    queries = tmp_path / "queries.jsonl"
    write_jsonl(
        queries,
        [
            {
                "query_id": "q1",
                "query": "question",
                "target_document_id": "d1",
                "split": "dev",
                "source_user": "alice",
                "question_type": "question",
            }
        ],
    )
    qrels = tmp_path / "qrels.tsv"
    qrels.write_text("q1\t0\td1\t1\n", encoding="utf-8")
    return mapping, state, queries, qrels, tmp_path / "run"


def _run_artifacts(run_dir: Path) -> RunResult:
    run_dir.mkdir(parents=True)
    (run_dir / "run.trec").write_text("q1 Q0 d1 1 1.0 tag\n", encoding="utf-8")
    write_jsonl(run_dir / "requests.jsonl", [{"query_id": "q1"}])
    write_jsonl(run_dir / "errors.jsonl", [])
    (run_dir / "run.json").write_text(json.dumps({"mode": "hybrid"}))
    return RunResult(run_dir, 1, 0, 0)


def test_pipeline_seeds_waits_maps_runs_and_scores(tmp_path: Path) -> None:
    mapping, state, queries, qrels, run_dir = _fixtures(tmp_path)

    def seed() -> SeedResult:
        rows = read_identifiers(state)
        rows["d1"]["stalwart_email_id"] = "stalwart-1"
        write_identifiers(state, rows)
        return SeedResult(1, 0, 0, 0, 0)

    called: list[str] = []

    def benchmark() -> RunResult:
        called.append("benchmark")
        return _run_artifacts(run_dir)

    result = execute_pipeline(
        mapping_path=mapping,
        state_path=state,
        queries_path=queries,
        qrels_path=qrels,
        run_dir=run_dir,
        settings=PipelineSettings(
            source_user="alice",
            split="dev",
            ingestion_timeout_seconds=1,
            poll_seconds=0,
        ),
        seed=seed,
        control_plane=FakeControlPlane(),  # type: ignore[arg-type]
        diagnostic=FakeDiagnostic("ready"),  # type: ignore[arg-type]
        benchmark=benchmark,
        sleep=lambda _: None,
    )
    assert result.status == "completed"
    assert called == ["benchmark"]
    rows = read_identifiers(state)
    assert rows["d1"]["resource_id"] == "resource-1"
    assert rows["d1"]["ingestion_state"] == "ready"
    assert result.score.metrics_path.is_file()


def test_pipeline_does_not_benchmark_after_terminal_ingestion_failure(
    tmp_path: Path,
) -> None:
    mapping, state, queries, qrels, run_dir = _fixtures(tmp_path)

    def seed() -> SeedResult:
        rows = read_identifiers(state)
        rows["d1"]["stalwart_email_id"] = "stalwart-1"
        write_identifiers(state, rows)
        return SeedResult(1, 0, 0, 0, 0)

    called = False

    def benchmark() -> RunResult:
        nonlocal called
        called = True
        return _run_artifacts(run_dir)

    with pytest.raises(IngestionError, match="ingestion state failed"):
        execute_pipeline(
            mapping_path=mapping,
            state_path=state,
            queries_path=queries,
            qrels_path=qrels,
            run_dir=run_dir,
            settings=PipelineSettings(
                source_user="alice",
                split="dev",
                ingestion_timeout_seconds=1,
                poll_seconds=0,
            ),
            seed=seed,
            control_plane=FakeControlPlane(),  # type: ignore[arg-type]
            diagnostic=FakeDiagnostic("failed"),  # type: ignore[arg-type]
            benchmark=benchmark,
            sleep=lambda _: None,
        )
    assert not called
    assert read_identifiers(state)["d1"]["ingestion_state"] == "failed"
