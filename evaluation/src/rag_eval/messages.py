"""Deterministic reconstruction and caching of RFC 5322 messages from EnronQA."""

from __future__ import annotations

import ast
import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from email import policy
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
from typing import Any

from rag_eval.io import atomic_write, iter_jsonl, write_json

CONVERTER_VERSION = "reconstructed-enronqa-v1"
MESSAGE_SOURCE = "reconstructed-enronqa"
_EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_SEPARATOR = "=" * 20


@dataclass(frozen=True, slots=True)
class MaterializedMessage:
    document_id: str
    mailbox: str
    source_path: str
    source_sha256: str
    generated_sha256: str
    converter_version: str
    path: Path


@dataclass(frozen=True, slots=True)
class MaterializationFailure:
    document_id: str
    reason: str


@dataclass(frozen=True, slots=True)
class MaterializationResult:
    created: int
    reused: int
    regenerated: int
    failed: int
    messages: tuple[MaterializedMessage, ...]
    failures: tuple[MaterializationFailure, ...]


def _header_value(text: str, name: str) -> str:
    prefix = f"{name}:"
    for line in text.splitlines():
        if line.lower().startswith(prefix.lower()):
            return " ".join(line[len(prefix) :].strip().split())
    return ""


def _safe_header(value: str) -> str | None:
    cleaned = " ".join(value.replace("\r", " ").replace("\n", " ").split())
    return cleaned or None


def _recipient_addresses(value: str) -> list[str]:
    if not value:
        return []
    candidates: list[str] = []
    try:
        parsed = ast.literal_eval(value)
    except (ValueError, SyntaxError):
        parsed = [value]
    if isinstance(parsed, (list, tuple)):
        candidates = [str(item) for item in parsed]
    else:
        candidates = [str(parsed)]
    addresses: list[str] = []
    for candidate in candidates:
        match = _EMAIL.search(candidate)
        if match and match.group(0).lower() not in addresses:
            addresses.append(match.group(0).lower())
    return addresses


def convert_document(document: dict[str, Any]) -> bytes:
    """Build deterministic RFC 5322 bytes from one prepared EnronQA document."""

    source_text = str(document["email"])
    document_id = str(document["document_id"])
    source_sha256 = str(document["content_sha256"])
    subject = _safe_header(_header_value(source_text, "Subject"))
    sender = _safe_header(_header_value(source_text, "Sender"))
    recipients = _recipient_addresses(_header_value(source_text, "Recipients"))
    message_id = (
        f"<enronqa-{document_id}-{source_sha256[:12]}-v1@evaluation.rosalind.invalid>"
    )

    message = EmailMessage(policy=policy.SMTP)
    message["Message-ID"] = message_id
    if subject:
        message["Subject"] = subject
    if sender:
        _, address = parseaddr(sender)
        if _EMAIL.fullmatch(address):
            message["From"] = address
    if recipients:
        message["To"] = ", ".join(recipients)
    message["X-Rosalind-Eval-Origin"] = MESSAGE_SOURCE
    message["X-Rosalind-Eval-Converter"] = CONVERTER_VERSION
    message["X-Rosalind-Eval-Document-ID"] = document_id
    message["X-Rosalind-Eval-Source-SHA256"] = source_sha256
    # Preserve the entire cleaned record so no searchable evidence is removed.
    message.set_content(source_text, subtype="plain", charset="utf-8", cte="8bit")
    return message.as_bytes(policy=policy.SMTP)


def _cache_paths(
    cache_dir: Path, document_id: str, source_sha256: str
) -> tuple[Path, Path]:
    root = (
        cache_dir
        / CONVERTER_VERSION
        / document_id[:2]
        / document_id
        / f"{source_sha256}.eml"
    )
    return root, root.with_suffix(".json")


def _metadata(document: dict[str, Any], generated_sha256: str) -> dict[str, str]:
    return {
        "converter_version": CONVERTER_VERSION,
        "document_id": str(document["document_id"]),
        "generated_sha256": generated_sha256,
        "mailbox": str(document["mailbox"]),
        "message_source": MESSAGE_SOURCE,
        "source_path": str(document["source_path"]),
        "source_sha256": str(document["content_sha256"]),
    }


def _valid_cache(
    eml_path: Path, metadata_path: Path, document: dict[str, Any]
) -> MaterializedMessage | None:
    if not eml_path.is_file() or not metadata_path.is_file():
        return None
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        digest = hashlib.sha256(eml_path.read_bytes()).hexdigest()
    except (OSError, ValueError):
        return None
    expected = _metadata(document, digest)
    if metadata != expected:
        return None
    return _message(document, digest, eml_path)


def _message(
    document: dict[str, Any], generated_sha256: str, path: Path
) -> MaterializedMessage:
    return MaterializedMessage(
        document_id=str(document["document_id"]),
        mailbox=str(document["mailbox"]),
        source_path=str(document["source_path"]),
        source_sha256=str(document["content_sha256"]),
        generated_sha256=generated_sha256,
        converter_version=CONVERTER_VERSION,
        path=path,
    )


def _materialize_document(
    document: dict[str, Any],
    cache_dir: Path,
    *,
    force: bool,
) -> tuple[MaterializedMessage, str]:
    eml_path, metadata_path = _cache_paths(
        cache_dir,
        str(document["document_id"]),
        str(document["content_sha256"]),
    )
    if not force:
        cached = _valid_cache(eml_path, metadata_path, document)
        if cached is not None:
            return cached, "reused"
    existed = eml_path.exists()
    raw = convert_document(document)
    digest = hashlib.sha256(raw).hexdigest()
    atomic_write(eml_path, raw)
    write_json(metadata_path, _metadata(document, digest))
    outcome = "regenerated" if existed else "created"
    return _message(document, digest, eml_path), outcome


def _document_index(dataset_dir: Path) -> dict[str, int]:
    documents_path = dataset_dir / "documents.jsonl"
    index_path = dataset_dir / "document-index.json"
    manifest_path = dataset_dir / "manifest.json"
    expected_hash = None
    if manifest_path.is_file():
        expected_hash = (
            json.loads(manifest_path.read_text())
            .get("files", {})
            .get("documents.jsonl")
        )
    if index_path.is_file():
        try:
            index = json.loads(index_path.read_text())
            if index.get("documents_sha256") == expected_hash:
                return {str(k): int(v) for k, v in index["offsets"].items()}
        except (ValueError, KeyError, TypeError):
            pass
    offsets: dict[str, int] = {}
    with documents_path.open("rb") as handle:
        while True:
            offset = handle.tell()
            line = handle.readline()
            if not line:
                break
            document_id = str(json.loads(line)["document_id"])
            offsets[document_id] = offset
    write_json(
        index_path,
        {"documents_sha256": expected_hash, "offsets": offsets},
    )
    return offsets


def _read_document(documents_path: Path, offset: int) -> dict[str, Any]:
    with documents_path.open("rb") as handle:
        handle.seek(offset)
        return dict(json.loads(handle.readline()))


def materialize_messages(
    dataset_dir: Path,
    cache_dir: Path,
    *,
    document_ids: set[str] | None = None,
    force: bool = False,
) -> MaterializationResult:
    documents_path = dataset_dir / "documents.jsonl"
    if not documents_path.is_file():
        raise ValueError(f"{documents_path} does not exist")
    created = reused = regenerated = 0
    messages: list[MaterializedMessage] = []
    failures: list[MaterializationFailure] = []
    documents: Iterable[dict[str, Any]]

    if document_ids is None:
        documents = iter_jsonl(documents_path)
    else:
        offsets = _document_index(dataset_dir)
        selected = sorted(document_ids)
        documents = []
        for document_id in selected:
            offset = offsets.get(document_id)
            if offset is not None:
                documents.append(_read_document(documents_path, offset))
        missing = document_ids - {str(item["document_id"]) for item in documents}
        failures.extend(
            MaterializationFailure(document_id, "document not found")
            for document_id in sorted(missing)
        )

    for document in documents:
        document_id = str(document["document_id"])
        if document_ids is not None and document_id not in document_ids:
            continue
        try:
            message, outcome = _materialize_document(document, cache_dir, force=force)
        except Exception as exc:
            failures.append(
                MaterializationFailure(
                    document_id, f"{type(exc).__name__}: {exc}"[:200]
                )
            )
            continue
        messages.append(message)
        if outcome == "created":
            created += 1
        elif outcome == "reused":
            reused += 1
        else:
            regenerated += 1

    return MaterializationResult(
        created=created,
        reused=reused,
        regenerated=regenerated,
        failed=len(failures),
        messages=tuple(messages),
        failures=tuple(failures),
    )
