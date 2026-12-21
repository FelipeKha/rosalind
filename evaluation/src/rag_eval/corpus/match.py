"""Match prepared EnronQA documents to original RFC 5322 files."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from pathlib import Path, PurePosixPath

from rag_eval.io import atomic_write, iter_jsonl, sha256_file

MATCH_COLUMNS = [
    "document_id",
    "user",
    "source_path",
    "raw_path",
    "source_sha256",
    "match_status",
    "match_method",
    "match_score",
    "reason",
    "stalwart_email_id",
    "seed_status",
    "seed_error",
    "resource_id",
]
TOKEN_PATTERN = re.compile(r"[a-z0-9]+")
MIN_CONTENT_OVERLAP = 0.35


@dataclass(frozen=True, slots=True)
class MatchResult:
    mapping_path: Path
    matched: int
    unmatched: int
    ambiguous: int
    content_mismatch: int


def _normalize_relative(value: str) -> str | None:
    path = PurePosixPath(value.strip().replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts:
        return None
    parts = [part for part in path.parts if part not in ("", ".")]
    return "/".join(parts) if parts else None


def _index_paths(
    root: Path,
) -> dict[tuple[str, str], list[tuple[str, Path]]]:
    by_tail: dict[tuple[str, str], list[tuple[str, Path]]] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        parts = PurePosixPath(relative).parts
        if len(parts) >= 2:
            by_tail.setdefault((parts[-2], parts[-1]), []).append((relative, path))
    return by_tail


def _normalized_text(message: EmailMessage) -> str:
    pieces: list[str] = []
    for header in ("subject", "from", "to", "cc", "bcc"):
        value = message.get(header)
        if value is not None:
            pieces.append(str(value))
    for part in message.walk():
        if part.is_multipart():
            continue
        if part.get_content_maintype() != "text":
            continue
        try:
            content = part.get_content()
        except (LookupError, UnicodeDecodeError):
            content = part.get_payload(decode=True) or b""
        if isinstance(content, bytes):
            content = content.decode("utf-8", errors="replace")
        if isinstance(content, str):
            pieces.append(content)
    return "\n".join(pieces)


def _tokens(text: str) -> set[str]:
    return {token for token in TOKEN_PATTERN.findall(text.lower()) if len(token) >= 3}


def content_overlap(cleaned_email: str, raw_message: bytes) -> float:
    """Return the share of cleaned-email tokens present in an original message."""

    source_tokens = _tokens(cleaned_email)
    if not source_tokens:
        return 0.0
    try:
        message = BytesParser(policy=policy.default).parsebytes(raw_message)
        original_tokens = _tokens(_normalized_text(message))
    except Exception:
        return 0.0
    return len(source_tokens & original_tokens) / len(source_tokens)


def match_sources(
    dataset_dir: Path,
    raw_corpus: Path,
    *,
    output: Path | None = None,
    min_overlap: float = MIN_CONTENT_OVERLAP,
) -> MatchResult:
    documents_path = dataset_dir / "documents.jsonl"
    if not documents_path.is_file():
        raise ValueError(f"{documents_path} does not exist")
    if not raw_corpus.is_dir():
        raise ValueError(f"{raw_corpus} is not a directory")

    by_tail = _index_paths(raw_corpus)
    mapping_path = output or dataset_dir / "source-mapping.csv"

    counts = {"matched": 0, "unmatched": 0, "ambiguous": 0, "content_mismatch": 0}
    rows: list[dict[str, str]] = []

    for document in iter_jsonl(documents_path):
        user = str(document["mailbox"])
        source_path = _normalize_relative(str(document["source_path"]))
        base = {column: "" for column in MATCH_COLUMNS}
        base.update(
            {
                "document_id": str(document["document_id"]),
                "user": user,
                "source_path": str(document["source_path"]),
                "source_sha256": str(document["content_sha256"]),
            }
        )
        if source_path is None:
            counts["unmatched"] += 1
            base.update(
                match_status="unmatched",
                reason="invalid source path",
            )
            rows.append(base)
            continue

        parts = PurePosixPath(source_path).parts
        tail = (parts[-2], parts[-1]) if len(parts) >= 2 else None
        candidates = by_tail.get(tail, []) if tail is not None else []
        matching_paths = [
            (relative, path)
            for relative, path in candidates
            if relative == source_path or relative.endswith("/" + source_path)
        ]

        if not matching_paths:
            counts["unmatched"] += 1
            base.update(match_status="unmatched", reason="no path match in raw corpus")
            rows.append(base)
            continue

        scored: list[tuple[float, str, Path]] = []
        for relative, path in matching_paths:
            try:
                raw = path.read_bytes()
            except OSError:
                continue
            score = content_overlap(str(document["email"]), raw)
            scored.append((score, relative, path))

        if not scored:
            counts["unmatched"] += 1
            base.update(match_status="unmatched", reason="candidate was unreadable")
            rows.append(base)
            continue

        scored.sort(key=lambda item: (-item[0], item[1]))
        best_score, best_relative, best_path = scored[0]
        passing = [item for item in scored if item[0] >= min_overlap]
        if not passing:
            counts["content_mismatch"] += 1
            base.update(
                match_status="content_mismatch",
                match_method="path+content",
                match_score=f"{best_score:.6f}",
                reason="path matched but content evidence was below threshold",
            )
            rows.append(base)
            continue

        if len(passing) > 1:
            second_score = passing[1][0]
            if best_score - second_score < 0.05:
                counts["ambiguous"] += 1
                base.update(
                    match_status="ambiguous",
                    match_method="path+content",
                    match_score=f"{best_score:.6f}",
                    reason=f"{len(passing)} candidate originals had similar content",
                )
                rows.append(base)
                continue

        counts["matched"] += 1
        base.update(
            match_status="matched",
            match_method="path+content",
            match_score=f"{best_score:.6f}",
            raw_path=best_path.relative_to(raw_corpus).as_posix(),
            source_sha256=sha256_file(best_path),
            reason=(
                "unique sufficiently similar original "
                f"({len(matching_paths)} path candidate)"
            ),
        )
        rows.append(base)

    header = ",".join(MATCH_COLUMNS) + "\n"
    body = "".join(
        ",".join('"' + row[column].replace('"', '""') + '"' for column in MATCH_COLUMNS)
        + "\n"
        for row in rows
    ).encode("utf-8")
    atomic_write(mapping_path, header.encode("utf-8") + body)

    return MatchResult(
        mapping_path=mapping_path,
        matched=counts["matched"],
        unmatched=counts["unmatched"],
        ambiguous=counts["ambiguous"],
        content_mismatch=counts["content_mismatch"],
    )


def read_mapping(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def write_mapping(path: Path, rows: list[dict[str, str]]) -> None:
    import io

    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=MATCH_COLUMNS)
    writer.writeheader()
    writer.writerows(rows)
    atomic_write(path, buffer.getvalue().encode("utf-8"))
