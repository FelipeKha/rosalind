"""Prepare local EnronQA parquet files into documents, queries, and target qrels."""

from __future__ import annotations

import json
import os
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pyarrow.parquet as pq  # type: ignore[import-untyped]

from rag_eval.io import sha256_file, sha256_text, stable_id, write_json

PREPARATION_VERSION = "enronqa-v1"
REQUIRED_COLUMNS = {
    "email",
    "path",
    "user",
    "questions",
    "rephrased_questions",
}


@dataclass(frozen=True, slots=True)
class PrepareResult:
    output: Path
    documents: int
    queries: int
    duplicate_documents: int
    path_conflicts: int


def _parquet_files(input_dir: Path, splits: tuple[str, ...]) -> dict[str, list[Path]]:
    data_dir = input_dir / "data"
    if not data_dir.is_dir():
        raise ValueError(f"{data_dir} is not a directory")
    files: dict[str, list[Path]] = {split: [] for split in splits}
    for path in sorted(data_dir.glob("*.parquet")):
        split = path.name.split("-", 1)[0]
        if split in files:
            files[split].append(path)
    missing = [split for split, paths in files.items() if not paths]
    if missing:
        raise ValueError(f"no parquet files found for split(s): {', '.join(missing)}")
    return files


def prepare_enronqa(
    input_dir: Path,
    output_dir: Path,
    *,
    splits: tuple[str, ...] = ("dev", "test"),
) -> PrepareResult:
    """Write a deduplicated corpus and split-preserving query/qrel files.

    The source rows are streamed in deterministic file order. A document is
    identified by mailbox, path, and cleaned email content; the same document
    appearing in dev and test is stored once while both splits keep their own
    queries.
    """

    files_by_split = _parquet_files(input_dir, splits)
    output_dir.mkdir(parents=True, exist_ok=True)

    documents_tmp = output_dir / ".documents.jsonl.tmp"
    queries_tmp = output_dir / ".queries.jsonl.tmp"
    qrels_tmp = output_dir / ".qrels.tsv.tmp"
    for temporary in (documents_tmp, queries_tmp, qrels_tmp):
        temporary.unlink(missing_ok=True)

    seen_documents: dict[str, tuple[str, str]] = {}
    path_hashes: dict[tuple[str, str], set[str]] = {}
    query_text_counts: Counter[tuple[str, str]] = Counter()
    duplicate_query_texts = 0
    duplicate_documents = 0
    rows = 0
    documents = 0
    queries = 0
    skipped_rows = 0
    path_conflict_examples: list[dict[str, str]] = []

    try:
        with (
            documents_tmp.open("wb") as documents_file,
            queries_tmp.open("wb") as queries_file,
            qrels_tmp.open("w", encoding="utf-8", newline="\n") as qrels_file,
        ):
            for split in splits:
                for source_file in files_by_split[split]:
                    parquet = pq.ParquetFile(source_file)
                    missing = REQUIRED_COLUMNS - set(parquet.schema_arrow.names)
                    if missing:
                        raise ValueError(
                            f"{source_file} is missing columns: {sorted(missing)}"
                        )

                    row_index = 0
                    for batch in parquet.iter_batches(
                        batch_size=1024,
                        columns=[
                            "email",
                            "path",
                            "user",
                            "questions",
                            "rephrased_questions",
                        ],
                    ):
                        for row in batch.to_pylist():
                            index = row_index
                            row_index += 1
                            rows += 1
                            email = row.get("email")
                            user = row.get("user")
                            source_path = row.get("path")
                            if (
                                not isinstance(email, str)
                                or not isinstance(user, str)
                                or not isinstance(source_path, str)
                            ):
                                skipped_rows += 1
                                continue
                            if (
                                not email.strip()
                                or not user.strip()
                                or not source_path.strip()
                            ):
                                skipped_rows += 1
                                continue

                            content_hash = sha256_text(email)
                            document_id = stable_id(
                                "d_", user, source_path, content_hash
                            )
                            key = (user, source_path)
                            path_hashes.setdefault(key, set()).add(content_hash)

                            if document_id not in seen_documents:
                                seen_documents[document_id] = key
                                documents += 1
                                documents_file.write(
                                    json.dumps(
                                        {
                                            "content_sha256": content_hash,
                                            "document_id": document_id,
                                            "email": email,
                                            "mailbox": user,
                                            "source_path": source_path,
                                        },
                                        ensure_ascii=False,
                                        sort_keys=True,
                                        separators=(",", ":"),
                                    ).encode("utf-8")
                                    + b"\n"
                                )
                            else:
                                duplicate_documents += 1

                            for question_type, field in (
                                ("question", "questions"),
                                ("rephrased_question", "rephrased_questions"),
                            ):
                                values = row.get(field) or []
                                if not isinstance(values, list):
                                    values = []
                                for question_index, text in enumerate(values):
                                    if not isinstance(text, str) or not text.strip():
                                        continue
                                    query_id = stable_id(
                                        "q_",
                                        split,
                                        source_file.name,
                                        index,
                                        question_type,
                                        question_index,
                                    )
                                    normalized = " ".join(text.split())
                                    text_key = (split, normalized)
                                    if query_text_counts[text_key]:
                                        duplicate_query_texts += 1
                                    query_text_counts[text_key] += 1
                                    queries += 1
                                    queries_file.write(
                                        json.dumps(
                                            {
                                                "query_id": query_id,
                                                "question_type": question_type,
                                                "query": normalized,
                                                "source_path": source_path,
                                                "source_user": user,
                                                "split": split,
                                                "target_document_id": document_id,
                                            },
                                            ensure_ascii=False,
                                            sort_keys=True,
                                            separators=(",", ":"),
                                        ).encode("utf-8")
                                        + b"\n"
                                    )
                                    qrels_file.write(
                                        f"{query_id}\t0\t{document_id}\t1\n"
                                    )
    except Exception:
        for temporary in (documents_tmp, queries_tmp, qrels_tmp):
            temporary.unlink(missing_ok=True)
        raise

    conflicts = {key: hashes for key, hashes in path_hashes.items() if len(hashes) > 1}
    for (user, source_path), hashes in list(conflicts.items())[:20]:
        path_conflict_examples.append(
            {
                "mailbox": user,
                "source_path": source_path,
                "distinct_contents": str(len(hashes)),
            }
        )

    documents_path = output_dir / "documents.jsonl"
    queries_path = output_dir / "queries.jsonl"
    qrels_path = output_dir / "qrels.tsv"
    os.replace(documents_tmp, documents_path)
    os.replace(queries_tmp, queries_path)
    os.replace(qrels_tmp, qrels_path)

    input_sources = [
        {
            "file": str(path.relative_to(input_dir)),
            "rows": pq.ParquetFile(path).metadata.num_rows,
            "sha256": sha256_file(path),
            "split": split,
        }
        for split in splits
        for path in files_by_split[split]
    ]
    report = {
        "duplicate_documents": duplicate_documents,
        "duplicate_query_texts_within_split": duplicate_query_texts,
        "path_conflict_examples": path_conflict_examples,
        "path_conflicts": len(conflicts),
        "rows_read": rows,
        "rows_skipped_missing_fields": skipped_rows,
    }
    report_path = output_dir / "preparation-report.json"
    write_json(report_path, report)

    manifest = {
        "documents": documents,
        "files": {
            name: sha256_file(output_dir / name)
            for name in (
                "documents.jsonl",
                "preparation-report.json",
                "qrels.tsv",
                "queries.jsonl",
            )
        },
        "inputs": input_sources,
        "preparation_version": PREPARATION_VERSION,
        "queries": queries,
        "splits": list(splits),
    }
    write_json(output_dir / "manifest.json", manifest)

    return PrepareResult(
        output=output_dir,
        documents=documents,
        queries=queries,
        duplicate_documents=duplicate_documents,
        path_conflicts=len(conflicts),
    )
