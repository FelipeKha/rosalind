from __future__ import annotations

import json
from pathlib import Path

from rag_eval.io import write_jsonl
from rag_eval.runs.score import score_run


def test_target_metrics_and_unavailable_queries(tmp_path: Path) -> None:
    run = tmp_path / "run"
    run.mkdir()
    (run / "run.trec").write_text(
        "q1 Q0 other 1 1.0 tag\nq1 Q0 d1 2 0.9 tag\nq2 Q0 other 1 1.0 tag\n",
        encoding="utf-8",
    )
    write_jsonl(
        run / "requests.jsonl",
        [{"query_id": "q1"}, {"query_id": "q2"}],
    )
    write_jsonl(run / "errors.jsonl", [])
    (run / "run.json").write_text(
        json.dumps({"mode": "hybrid", "queries_executed": 2}),
        encoding="utf-8",
    )
    qrels = tmp_path / "qrels.tsv"
    qrels.write_text(
        "q1\t0\td1\t1\nq2\t0\td2\t1\nq3\t0\td3\t1\n",
        encoding="utf-8",
    )
    queries = tmp_path / "queries.jsonl"
    write_jsonl(
        queries,
        [
            {"query_id": "q1", "split": "test", "question_type": "question"},
            {
                "query_id": "q2",
                "split": "test",
                "question_type": "rephrased_question",
            },
            {"query_id": "q3", "split": "test", "question_type": "question"},
        ],
    )
    result = score_run(run, qrels_path=qrels, queries_path=queries)
    assert result.evaluated == 2
    assert result.excluded == 1
    metrics = json.loads((run / "metrics.json").read_text())
    overall = metrics["overall"]
    assert overall["hit@1"] == 0.0
    assert overall["hit@5"] == 0.5
    assert overall["hit@10"] == 0.5
    assert overall["mrr"] == 0.25
    assert metrics["groups"]["test/question"]["mrr"] == 0.5
    assert metrics["groups"]["test/rephrased_question"]["mrr"] == 0.0
    report = (run / "report.md").read_text()
    assert "not exhaustive precision or recall" in report
    assert "other" not in report
