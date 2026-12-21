"""Resumable orchestration from seeding through the first scored baseline."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from rag_eval.control_plane import ControlPlaneClient, trigger_ingestion
from rag_eval.corpus.match import read_mapping
from rag_eval.diagnostics import DiagnosticClient, MessageState
from rag_eval.io import iter_jsonl
from rag_eval.runs.execute import RunResult
from rag_eval.runs.score import ScoreResult, score_run
from rag_eval.seeding.seed import SeedResult
from rag_eval.state import read_identifiers, write_identifiers


class IngestionError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class PipelineSettings:
    source_user: str
    split: str
    ingestion_timeout_seconds: float = 900.0
    ingestion_prepare_timeout_seconds: float = 120.0
    poll_seconds: float = 10.0


@dataclass(frozen=True, slots=True)
class PipelineResult:
    status: str
    seed: SeedResult | None
    score: ScoreResult


def _completed_score(
    run_dir: Path,
    *,
    qrels_path: Path,
    queries_path: Path,
) -> ScoreResult | None:
    manifest = run_dir / "run.json"
    metrics = run_dir / "metrics.json"
    report = run_dir / "report.md"
    if not manifest.is_file():
        return None
    if not metrics.is_file() or not report.is_file():
        return score_run(
            run_dir,
            qrels_path=qrels_path,
            queries_path=queries_path,
        )
    payload = json.loads(metrics.read_text(encoding="utf-8"))
    return ScoreResult(
        metrics,
        report,
        evaluated=int(payload.get("overall", {}).get("evaluated_queries", 0)),
        excluded=int(payload.get("excluded_qrels_queries", 0)),
    )


def _wait_for_ingestion(
    diagnostic: DiagnosticClient,
    *,
    expected: dict[str, str],
    identifiers: dict[str, dict[str, str]],
    state_path: Path,
    timeout_seconds: float,
    poll_seconds: float,
    sleep: Callable[[float], None],
) -> None:
    deadline = time.monotonic() + timeout_seconds
    while True:
        states = diagnostic.lookup(list(expected.values()))
        terminal: list[tuple[str, MessageState]] = []
        for document_id, source_email_id in expected.items():
            message = states[source_email_id]
            row = identifiers[document_id]
            if message.resource_id:
                row["resource_id"] = message.resource_id
            row["ingestion_state"] = message.state
            row["ingestion_error"] = message.error or ""
            if message.state in ("failed", "deleted"):
                terminal.append((document_id, message))
        write_identifiers(state_path, identifiers)

        if terminal:
            kinds = sorted({state.state for _, state in terminal})
            raise IngestionError(
                f"{len(terminal)} seeded message(s) ended in ingestion state "
                f"{', '.join(kinds)}; partial benchmark was not started"
            )
        if all(states[source_id].state == "ready" for source_id in expected.values()):
            return
        remaining = max(0.0, deadline - time.monotonic())
        if remaining <= 0:
            pending = sum(
                states[source_id].state != "ready" for source_id in expected.values()
            )
            raise IngestionError(
                f"ingestion did not become ready within {timeout_seconds:g}s; "
                f"{pending} message(s) remain pending or missing"
            )
        sleep(min(poll_seconds, remaining))


def execute_pipeline(
    *,
    mapping_path: Path,
    state_path: Path,
    queries_path: Path,
    qrels_path: Path,
    run_dir: Path,
    settings: PipelineSettings,
    seed: Callable[[], SeedResult],
    control_plane: ControlPlaneClient,
    diagnostic: DiagnosticClient,
    benchmark: Callable[[], RunResult],
    sleep: Callable[[float], None] = time.sleep,
) -> PipelineResult:
    existing = _completed_score(
        run_dir,
        qrels_path=qrels_path,
        queries_path=queries_path,
    )
    if existing is not None:
        return PipelineResult("already_scored", None, existing)

    if run_dir.exists() and any(run_dir.iterdir()):
        raise ValueError(
            f"{run_dir} contains an incomplete run; use a new run directory"
        )

    identifiers = read_identifiers(state_path)
    mapped = [
        row
        for row in read_mapping(mapping_path)
        if row.get("user") == settings.source_user
        and row.get("match_status") == "matched"
    ]
    if not mapped:
        raise ValueError(
            f"no matched source messages for user {settings.source_user!r}"
        )
    selected_queries = [
        query
        for query in iter_jsonl(queries_path)
        if query.get("split") == settings.split
        and query.get("source_user") == settings.source_user
    ]
    if not selected_queries:
        raise ValueError(
            f"no queries for user {settings.source_user!r} in split {settings.split!r}"
        )
    expected_documents = [row["document_id"] for row in mapped]
    for document_id in expected_documents:
        identifiers.setdefault(
            document_id,
            {
                "document_id": document_id,
                "stalwart_email_id": "",
                "resource_id": "",
                "seed_status": "",
                "seed_error": "",
                "ingestion_state": "",
                "ingestion_error": "",
            },
        )

    seeded = seed()
    if seeded.failed:
        raise IngestionError(
            f"{seeded.failed} message(s) failed to seed; ingestion was not started"
        )
    identifiers = read_identifiers(state_path)
    for document_id in expected_documents:
        identifiers.setdefault(
            document_id,
            {
                "document_id": document_id,
                "stalwart_email_id": "",
                "resource_id": "",
                "seed_status": "",
                "seed_error": "",
                "ingestion_state": "",
                "ingestion_error": "",
            },
        )
    expected: dict[str, str] = {}
    for document_id in expected_documents:
        source_email_id = identifiers[document_id].get("stalwart_email_id", "")
        if not source_email_id:
            raise IngestionError(
                f"document {document_id} has no Stalwart email ID after seeding"
            )
        expected[document_id] = source_email_id

    trigger_ingestion(
        control_plane,
        timeout_seconds=settings.ingestion_prepare_timeout_seconds,
        poll_seconds=min(settings.poll_seconds, 2.0),
    )
    _wait_for_ingestion(
        diagnostic,
        expected=expected,
        identifiers=identifiers,
        state_path=state_path,
        timeout_seconds=settings.ingestion_timeout_seconds,
        poll_seconds=settings.poll_seconds,
        sleep=sleep,
    )

    for query in selected_queries:
        target = str(query["target_document_id"])
        if not identifiers.get(target, {}).get("resource_id"):
            raise IngestionError(
                f"query target {target} has no resource ID after ingestion"
            )

    result = benchmark()
    score = score_run(
        result.run_dir,
        qrels_path=qrels_path,
        queries_path=queries_path,
    )
    return PipelineResult("completed", seeded, score)
