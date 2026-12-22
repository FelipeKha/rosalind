"""Immutable one-account/one-target smoke plans."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from rag_eval.corpus.match import read_mapping
from rag_eval.io import iter_jsonl, sha256_file
from rag_eval.messages import CONVERTER_VERSION, MESSAGE_SOURCE


@dataclass(frozen=True, slots=True)
class RunPlan:
    id: str
    split: str
    account: str
    query_ids: tuple[str, ...]
    emails: int
    source: str = MESSAGE_SOURCE


@dataclass(frozen=True, slots=True)
class ResolvedPlan:
    id: str
    split: str
    account: str
    query_ids: tuple[str, ...]
    emails: int
    target_document_id: str
    target_source_sha256: str
    target_raw_path: str
    dataset_manifest_sha256: str
    message_source: str
    converter_version: str

    def as_json(self) -> dict[str, object]:
        return {
            "account": self.account,
            "dataset_manifest_sha256": self.dataset_manifest_sha256,
            "emails": self.emails,
            "converter_version": self.converter_version,
            "id": self.id,
            "message_source": self.message_source,
            "query_ids": list(self.query_ids),
            "split": self.split,
            "target_source_sha256": self.target_source_sha256,
            "target_document_id": self.target_document_id,
            "target_raw_path": self.target_raw_path,
        }


def load_plan(path: Path) -> RunPlan:
    with path.open("rb") as handle:
        payload = tomllib.load(handle)
    try:
        plan = RunPlan(
            id=str(payload["id"]),
            split=str(payload["split"]),
            account=str(payload["account"]),
            query_ids=tuple(str(value) for value in payload["query_ids"]),
            emails=int(payload["emails"]),
            source=str(payload.get("source", MESSAGE_SOURCE)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid run plan in {path}: {exc}") from exc
    if not plan.id.strip() or not plan.account.strip():
        raise ValueError("run plan id and account must not be empty")
    if not plan.query_ids:
        raise ValueError("run plan must pin at least one query_id")
    if plan.emails < 1:
        raise ValueError("run plan emails must be at least 1")
    return plan


def resolve_plan(
    plan: RunPlan,
    *,
    dataset_dir: Path,
) -> ResolvedPlan:
    queries_by_id = {
        str(query["query_id"]): query
        for query in iter_jsonl(dataset_dir / "queries.jsonl")
    }
    selected = []
    for query_id in plan.query_ids:
        query = queries_by_id.get(query_id)
        if query is None:
            raise ValueError(f"query {query_id} is not in the prepared dataset")
        if query.get("split") != plan.split:
            raise ValueError(f"query {query_id} is not in split {plan.split}")
        if query.get("source_user") != plan.account:
            raise ValueError(f"query {query_id} does not belong to {plan.account}")
        selected.append(query)

    targets = {str(query["target_document_id"]) for query in selected}
    if len(targets) != 1:
        raise ValueError(
            "smoke plan must resolve exactly one target email; "
            f"the selected queries reference {len(targets)}"
        )
    target = next(iter(targets))
    if plan.source not in (MESSAGE_SOURCE, "original-enron"):
        raise ValueError(f"unsupported message source {plan.source!r}")
    if plan.emails != 1:
        raise ValueError(
            "this smoke implementation supports emails = 1 and no non-target fill"
        )

    if plan.source == MESSAGE_SOURCE:
        document = next(
            (
                row
                for row in iter_jsonl(dataset_dir / "documents.jsonl")
                if row.get("document_id") == target
            ),
            None,
        )
        if document is None:
            raise ValueError(f"target {target} is not in documents.jsonl")
        source_sha256 = str(document["content_sha256"])
        raw_path = ""
        converter_version = CONVERTER_VERSION
    else:
        matches = {
            row["document_id"]: row
            for row in read_mapping(dataset_dir / "source-mapping.csv")
        }
        match = matches.get(target)
        if match is None:
            raise ValueError(f"target {target} has no source-matching record")
        if match.get("match_status") != "matched" or not match.get("raw_path"):
            raise ValueError(f"target {target} has no matched original message")
        source_sha256 = match.get("source_sha256", "")
        raw_path = match["raw_path"]
        converter_version = ""

    return ResolvedPlan(
        id=plan.id,
        split=plan.split,
        account=plan.account,
        query_ids=plan.query_ids,
        emails=plan.emails,
        target_document_id=target,
        target_source_sha256=source_sha256,
        target_raw_path=raw_path,
        dataset_manifest_sha256=sha256_file(dataset_dir / "manifest.json"),
        message_source=plan.source,
        converter_version=converter_version,
    )
