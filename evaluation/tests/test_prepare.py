from __future__ import annotations

import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from rag_eval.corpus.prepare import prepare_enronqa
from rag_eval.io import iter_jsonl


def _write_split(root: Path, split: str, rows: list[dict[str, object]]) -> None:
    data_dir = root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist(
        rows,
        schema=pa.schema(
            [
                ("email", pa.string()),
                ("questions", pa.list_(pa.string())),
                ("rephrased_questions", pa.list_(pa.string())),
                ("gold_answers", pa.list_(pa.string())),
                ("path", pa.string()),
                ("user", pa.string()),
                ("questions_count", pa.int64()),
            ]
        ),
    )
    pq.write_table(table, data_dir / f"{split}-00000-of-00001.parquet")


def _row(
    email: str,
    path: str,
    *,
    user: str = "alice",
    questions: list[str] | None = None,
    rephrased: list[str] | None = None,
) -> dict[str, object]:
    return {
        "email": email,
        "questions": questions or [],
        "rephrased_questions": rephrased or [],
        "gold_answers": ["SECRET ANSWER"],
        "path": path,
        "user": user,
        "questions_count": len(questions or []),
    }


def test_prepare_deduplicates_documents_but_preserves_split_queries(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    _write_split(
        source,
        "dev",
        [
            _row("Email body one", "alice/inbox/1.", questions=["Dev question?"]),
            _row("Email body two", "alice/inbox/2.", questions=["Second?"]),
        ],
    )
    _write_split(
        source,
        "test",
        [
            _row(
                "Email body one",
                "alice/inbox/1.",
                questions=["Test question?"],
                rephrased=["Repeated meaning?"],
            )
        ],
    )
    output = tmp_path / "prepared"
    result = prepare_enronqa(source, output, splits=("dev", "test"))
    assert result.documents == 2
    assert result.queries == 4
    assert result.duplicate_documents == 1

    documents = list(iter_jsonl(output / "documents.jsonl"))
    queries = list(iter_jsonl(output / "queries.jsonl"))
    assert len(documents) == 2
    assert {query["split"] for query in queries} == {"dev", "test"}
    assert {query["question_type"] for query in queries} == {
        "question",
        "rephrased_question",
    }
    all_text = (output / "documents.jsonl").read_text() + (
        output / "queries.jsonl"
    ).read_text()
    assert "SECRET ANSWER" not in all_text
    assert "gold_answers" not in all_text

    targets = {query["query_id"]: query["target_document_id"] for query in queries}
    qrels = [
        line.split("\t") for line in (output / "qrels.tsv").read_text().splitlines()
    ]
    assert len(qrels) == len(queries)
    assert all(targets[row[0]] == row[2] and row[3] == "1" for row in qrels)

    first = {
        name: (output / name).read_bytes()
        for name in ("documents.jsonl", "queries.jsonl", "qrels.tsv", "manifest.json")
    }
    prepare_enronqa(source, output, splits=("dev", "test"))
    assert first == {
        name: (output / name).read_bytes()
        for name in ("documents.jsonl", "queries.jsonl", "qrels.tsv", "manifest.json")
    }


def test_prepare_records_path_conflicts(tmp_path: Path) -> None:
    source = tmp_path / "source"
    _write_split(
        source,
        "dev",
        [
            _row("First content", "alice/inbox/1."),
            _row("Different content", "alice/inbox/1."),
        ],
    )
    output = tmp_path / "prepared"
    result = prepare_enronqa(source, output, splits=("dev",))
    assert result.documents == 2
    assert result.path_conflicts == 1
    report = json.loads((output / "preparation-report.json").read_text())
    assert report["path_conflicts"] == 1
